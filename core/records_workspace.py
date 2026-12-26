"""Records Document-Style Folder System, Versioning, Schema Registry & Auto-Filing.

Implements Prompt 02 R1:
- Tenant-scoped parent/child folder tree with unlimited depth (`record_folders`)
- 16 immutable standard system folders auto-created on company create/join
- Document versioning (`record_documents`, `record_versions`), restore, soft-delete + retention
- Record-type schema registry (12 types, including licence expiry/issuer/reminders)
- Antivirus scanning (ClamAV / EICAR rejection), size limits, storage quota tracking
- All byte paths confined via `core.path_safety.safe_tenant_join` / `validate_relative_key`
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.db import db, tenant_scope as db_tenant_scope
from core.path_safety import (
    PathSafetyError,
    validate_relative_key,
    validate_single_segment,
)
from core.ports.antivirus import resolve_antivirus_provider
from core.ports.base import PortStatus
from core.ports.storage import resolve_storage_provider


logger = logging.getLogger("zonata.records.workspace")


STANDARD_SYSTEM_FOLDERS: List[Dict[str, Any]] = [
    {"name": "Company profile", "sort": 1, "retention_years": 7},
    {"name": "Legal and licences", "sort": 2, "retention_years": 7},
    {"name": "Finance", "sort": 3, "retention_years": 7},
    {"name": "HR and people", "sort": 4, "retention_years": 7},
    {"name": "Operations", "sort": 5, "retention_years": 3},
    {"name": "Sales and marketing", "sort": 6, "retention_years": 3},
    {"name": "Technology", "sort": 7, "retention_years": 3},
    {"name": "Compliance and risk", "sort": 8, "retention_years": 7},
    {"name": "Strategy and board", "sort": 9, "retention_years": 7},
    {"name": "SOP library", "sort": 10, "retention_years": 5},
    {"name": "KRA and KPI", "sort": 11, "retention_years": 5},
    {"name": "Training", "sort": 12, "retention_years": 3},
    {"name": "Reports", "sort": 13, "retention_years": 5},
    {"name": "Agents and employees", "sort": 14, "retention_years": 3},
    {"name": "Evidence", "sort": 15, "retention_years": 7},
    {"name": "Exports", "sort": 16, "retention_years": 7},
]

RECORD_TYPE_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "document": {"label": "Document", "retention_years": 3, "fields": ["summary", "owner", "tags"]},
    "file": {"label": "File", "retention_years": 3, "fields": ["summary", "tags"]},
    "licence": {
        "label": "Licence / Permit",
        "retention_years": 7,
        "fields": ["issuer", "number", "issue_date", "expiry_date", "renewal_reminder_days"],
    },
    "contract": {"label": "Contract", "retention_years": 7, "fields": ["counterparty", "effective_date", "expiry_date"]},
    "policy": {"label": "Policy", "retention_years": 7, "fields": ["owner", "effective_date", "review_date"]},
    "sop": {"label": "Standard Operating Procedure", "retention_years": 5, "fields": ["sop_code", "department", "version_label"]},
    "report": {"label": "Report", "retention_years": 5, "fields": ["period", "author", "verification_state"]},
    "minutes": {"label": "Meeting Minutes", "retention_years": 5, "fields": ["meeting_date", "attendees"]},
    "decision": {"label": "Decision", "retention_years": 7, "fields": ["decided_by", "decision_date", "rationale"]},
    "operation_record": {"label": "Operation Record", "retention_years": 3, "fields": ["shift", "operator", "status"]},
    "evidence": {"label": "Evidence", "retention_years": 7, "fields": ["action_id", "hash_ref"]},
    "data_record": {"label": "Data Record", "retention_years": 3, "fields": ["source", "schema_name"]},
    "kra": {"label": "Key Result Area", "retention_years": 5, "fields": ["employee_id", "role_title", "weight_percentage"]},
    "kpi": {"label": "Key Performance Indicator", "retention_years": 5, "fields": ["kpi_code", "formula", "data_source_feed"]},
    "training": {"label": "Training & Certification", "retention_years": 5, "fields": ["programme_id", "audience", "pass_mark"]},
    "workflow": {"label": "Corporate Workflow", "retention_years": 5, "fields": ["workflow_code", "owner", "sla_hours"]},
    "strategy": {"label": "Strategy & Board Pack", "retention_years": 7, "fields": ["version", "build_mode", "archetype_id"]},
}

DEFAULT_MAX_UPLOAD_MB = 40
DEFAULT_STORAGE_QUOTA_BYTES = 1024 * 1024 * 1024  # 1 GiB free-tier default
RECORDS_BUCKET = "zonata-records"

_TABLE_LOCK = threading.Lock()
_ENSURED_KEYS: set[str] = set()


class RecordsWorkspaceError(Exception):
    """Domain error mapped cleanly to HTTP responses."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        detail: Any = None,
        extra: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail
        self.extra = extra or {}

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"error": self.message, "code": self.code}
        if self.detail is not None:
            payload["detail"] = self.detail
        if self.extra:
            payload.update(self.extra)
        return payload


def _extract_searchable_text(raw: bytes, mime: str, filename: str) -> str:
    if not raw:
        return ""
    m = (mime or "").lower()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if m.startswith("text/") or m in ("application/json", "application/xml") or ext in ("txt", "md", "csv", "json", "log", "html"):
        return raw[:65536].decode("utf-8", errors="ignore")
    if ext == "pdf" or m == "application/pdf":
        # Lightweight ASCII printable extractor so uploaded PDFs are searchable without heavy native deps.
        runs = re.findall(rb"[A-Za-z0-9][A-Za-z0-9 _.,:/@-]{3,}", raw[:131072])
        return " ".join(r.decode("ascii", errors="ignore") for r in runs[:500])[:16384]
    return ""


def _effective_upload_limit_bytes(tenant_id: str, company_id: str = "comp_primary") -> int:
    env_override = os.environ.get("ZONATA_MAX_UPLOAD_BYTES")
    if env_override and str(env_override).isdigit():
        return int(env_override)
    limit_mb = DEFAULT_MAX_UPLOAD_MB
    try:
        from core.free_tier_guard import PROFILES
        free_mb = int((PROFILES.get("free") or {}).get("max_upload_mb") or DEFAULT_MAX_UPLOAD_MB)
        limit_mb = min(limit_mb, free_mb)
    except Exception:
        pass
    try:
        from core.settings.errors import SettingsLookupError
        from core.settings.service import settings_v2_service
        val = settings_v2_service.resolve_runtime_value(
            "files_max_upload_mb",
            tenant_id=tenant_id,
            company_id=company_id,
            default=None,
        )
        if val is not None:
            limit_mb = min(limit_mb, max(1, int(val)))
        dval = settings_v2_service.resolve_runtime_value(
            "data_max_file_upload_mb",
            tenant_id=tenant_id,
            company_id=company_id,
            default=None,
        )
        if dval is not None:
            limit_mb = min(limit_mb, max(1, int(dval)))
    except SettingsLookupError:
        return 0
    except Exception:
        pass
    return limit_mb * 1024 * 1024


def _storage_quota_bytes(tenant_id: str = "tnt_primary", company_id: str = "comp_primary") -> int:
    env_q = os.environ.get("ZONATA_STORAGE_QUOTA_BYTES")
    if env_q and str(env_q).isdigit():
        return int(env_q)
    try:
        from core.settings.service import settings_v2_service
        gb = settings_v2_service.resolve_runtime_value(
            "ent_tenant_storage_quota_gb",
            tenant_id=tenant_id,
            company_id=company_id,
            default=None,
        )
        if gb is not None and float(gb) > 0:
            return int(float(gb) * 1024 * 1024 * 1024)
    except Exception:
        pass
    return DEFAULT_STORAGE_QUOTA_BYTES


class RecordFolderService:
    """Tenant-isolated document-style folder & versioned records manager."""

    def __init__(self, tenant_id: str, company_id: Optional[str] = None):
        self.tenant_id = validate_single_segment(tenant_id, label="tenant_id")
        self.company_id = validate_single_segment(company_id or "comp_primary", label="company_id")
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        key = f"{getattr(db, 'dialect', 'sqlite')}|{getattr(db, 'db_path', '')}|{id(db)}"
        if key in _ENSURED_KEYS:
            return
        with _TABLE_LOCK:
            if key in _ENSURED_KEYS:
                return
            with db.get_connection() as conn:
                if not db.pg_tables_ready(conn, "record_folders", "record_documents", "record_versions"):
                    if db.is_postgresql():
                        raise RuntimeError(
                            "PostgreSQL record tables are missing; apply migration 0045 before serving Records"
                        )
                    stmts = [
                        """
                        CREATE TABLE IF NOT EXISTS record_folders (
                            id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL,
                            company_id TEXT NOT NULL DEFAULT 'comp_primary',
                            parent_id TEXT,
                            name TEXT NOT NULL,
                            kind TEXT NOT NULL DEFAULT 'user',
                            sort INTEGER NOT NULL DEFAULT 0,
                            created_by TEXT NOT NULL DEFAULT 'system',
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            deleted_at REAL
                        )
                        """,
                        "CREATE INDEX IF NOT EXISTS idx_record_folders_tenant_parent ON record_folders(tenant_id, company_id, parent_id)",
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_record_folders_sibling_unique ON record_folders(tenant_id, company_id, COALESCE(parent_id, ''), lower(name)) WHERE deleted_at IS NULL",
                        """
                        CREATE TABLE IF NOT EXISTS record_documents (
                            id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL,
                            company_id TEXT NOT NULL DEFAULT 'comp_primary',
                            folder_id TEXT NOT NULL,
                            record_type TEXT NOT NULL,
                            title TEXT NOT NULL,
                            metadata TEXT NOT NULL DEFAULT '{}',
                            current_version INTEGER NOT NULL DEFAULT 1,
                            retention_until REAL,
                            classification TEXT NOT NULL DEFAULT 'INTERNAL',
                            content_text TEXT DEFAULT '',
                            created_by TEXT NOT NULL DEFAULT 'user',
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            deleted_at REAL
                        )
                        """,
                        "CREATE INDEX IF NOT EXISTS idx_record_documents_folder ON record_documents(tenant_id, company_id, folder_id)",
                        "CREATE INDEX IF NOT EXISTS idx_record_documents_type ON record_documents(tenant_id, company_id, record_type)",
                        """
                        CREATE TABLE IF NOT EXISTS record_versions (
                            id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL,
                            document_id TEXT NOT NULL,
                            version INTEGER NOT NULL,
                            storage_key TEXT NOT NULL,
                            storage_provider TEXT NOT NULL DEFAULT 'local',
                            sha256 TEXT NOT NULL,
                            size INTEGER NOT NULL DEFAULT 0,
                            mime TEXT NOT NULL DEFAULT 'application/octet-stream',
                            filename TEXT NOT NULL DEFAULT '',
                            uploaded_by TEXT NOT NULL DEFAULT 'user',
                            created_at REAL NOT NULL,
                            UNIQUE(document_id, version)
                        )
                        """,
                        "CREATE INDEX IF NOT EXISTS idx_record_versions_doc ON record_versions(tenant_id, document_id, version)",
                    ]
                    for s in stmts:
                        conn.execute(s)
                    conn.commit()
            _ENSURED_KEYS.add(key)

    def _clean_cid(self, company_id: Optional[str]) -> str:
        return validate_single_segment(company_id or self.company_id, label="company_id")

    # -------------------------------------------------------- system folders
    def ensure_system_folders(self, company_id: Optional[str] = None) -> List[Dict[str, Any]]:
        cid = self._clean_cid(company_id)
        now = time.time()
        with db.get_connection() as conn:
            existing = conn.execute(
                "SELECT id, lower(name) AS lname FROM record_folders "
                "WHERE tenant_id = ? AND company_id = ? AND parent_id IS NULL AND deleted_at IS NULL",
                (self.tenant_id, cid),
            ).fetchall()
            present = {str(r["lname"]) for r in existing}
            created_any = False
            for spec in STANDARD_SYSTEM_FOLDERS:
                if spec["name"].lower() in present:
                    continue
                fid = f"rf_{uuid.uuid4().hex[:12]}"
                try:
                    conn.execute(
                        """
                        INSERT INTO record_folders (
                            id, tenant_id, company_id, parent_id, name, kind, sort,
                            created_by, created_at, updated_at, deleted_at
                        ) VALUES (?, ?, ?, NULL, ?, 'system', ?, 'system', ?, ?, NULL)
                        """,
                        (fid, self.tenant_id, cid, spec["name"], spec["sort"], now, now),
                    )
                    created_any = True
                except Exception:
                    pass
            if created_any:
                conn.commit()
            rows = conn.execute(
                "SELECT * FROM record_folders "
                "WHERE tenant_id = ? AND company_id = ? AND deleted_at IS NULL "
                "ORDER BY sort ASC, lower(name) ASC",
                (self.tenant_id, cid),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_system_folder(self, name: str, company_id: Optional[str] = None) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        folders = self.ensure_system_folders(cid)
        target = name.strip().lower()
        for f in folders:
            if f["kind"] == "system" and f["name"].strip().lower() == target:
                return f
        # Fallback by prefix or Operations
        for f in folders:
            if f["kind"] == "system":
                return f
        raise RecordsWorkspaceError("FOLDER_NOT_FOUND", "System folder missing", status=404)

    def _require_folder(self, folder_id: str, company_id: Optional[str] = None, include_deleted: bool = False) -> Dict[str, Any]:
        sql = "SELECT * FROM record_folders WHERE id = ? AND tenant_id = ?"
        params: List[Any] = [folder_id, self.tenant_id]
        if company_id:
            sql += " AND company_id = ?"
            params.append(self._clean_cid(company_id))
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        with db.get_connection() as conn:
            row = conn.execute(sql, tuple(params)).fetchone()
        if not row:
            raise RecordsWorkspaceError("FOLDER_NOT_FOUND", "Folder not found", status=404)
        return dict(row)

    def list_folders(self, company_id: Optional[str] = None) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        rows = self.ensure_system_folders(cid)
        with db.get_connection() as conn:
            doc_counts = conn.execute(
                "SELECT folder_id, COUNT(*) AS cnt FROM record_documents "
                "WHERE tenant_id = ? AND company_id = ? AND deleted_at IS NULL GROUP BY folder_id",
                (self.tenant_id, cid),
            ).fetchall()
        counts_map = {r["folder_id"]: int(r["cnt"]) for r in doc_counts}
        by_id: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            item = dict(r)
            item["document_count"] = counts_map.get(item["id"], 0)
            item["children"] = []
            by_id[item["id"]] = item
        roots: List[Dict[str, Any]] = []
        for item in by_id.values():
            pid = item.get("parent_id")
            if pid and pid in by_id:
                by_id[pid]["children"].append(item)
            else:
                roots.append(item)
        return {
            "folders": list(by_id.values()),
            "tree": roots,
            "record_types": RECORD_TYPE_SCHEMAS,
        }

    def create_folder(
        self,
        name: str,
        *,
        company_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        created_by: str = "user",
    ) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        self.ensure_system_folders(cid)
        try:
            clean_name = validate_single_segment(name, label="folder name")
        except PathSafetyError as exc:
            raise RecordsWorkspaceError("INVALID_PATH", str(exc), status=400)
        if len(clean_name) > 120:
            raise RecordsWorkspaceError("INVALID_NAME", "Folder name must be <= 120 characters", status=400)

        if parent_id:
            parent = self._require_folder(parent_id, company_id=cid)
            parent_id = parent["id"]

        fid = f"rf_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with db.get_connection() as conn:
            dup = conn.execute(
                "SELECT 1 FROM record_folders WHERE tenant_id = ? AND company_id = ? "
                "AND COALESCE(parent_id, '') = ? AND lower(name) = lower(?) AND deleted_at IS NULL",
                (self.tenant_id, cid, parent_id or "", clean_name),
            ).fetchone()
            if dup:
                raise RecordsWorkspaceError("FOLDER_ALREADY_EXISTS", "A folder with this name already exists here", status=409)
            try:
                conn.execute(
                    """
                    INSERT INTO record_folders (
                        id, tenant_id, company_id, parent_id, name, kind, sort,
                        created_by, created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, ?, 'user', 100, ?, ?, ?, NULL)
                    """,
                    (fid, self.tenant_id, cid, parent_id, clean_name, created_by, now, now),
                )
                conn.commit()
            except Exception as exc:
                conn.rollback()
                msg = str(exc).lower()
                if "unique" in msg or "duplicate" in msg or "constraint" in msg:
                    raise RecordsWorkspaceError("FOLDER_ALREADY_EXISTS", "A folder with this name already exists here", status=409) from exc
                raise
        return self._require_folder(fid, company_id=cid)

    def rename_folder(self, folder_id: str, new_name: str) -> Dict[str, Any]:
        folder = self._require_folder(folder_id)
        if folder["kind"] == "system":
            raise RecordsWorkspaceError("SYSTEM_FOLDER_IMMUTABLE", "System folders cannot be renamed", status=403)
        try:
            clean_name = validate_single_segment(new_name, label="folder name")
        except PathSafetyError as exc:
            raise RecordsWorkspaceError("INVALID_PATH", str(exc), status=400)
        with db.get_connection() as conn:
            dup = conn.execute(
                "SELECT 1 FROM record_folders WHERE tenant_id = ? AND company_id = ? "
                "AND COALESCE(parent_id, '') = ? AND lower(name) = lower(?) AND id <> ? AND deleted_at IS NULL",
                (self.tenant_id, folder["company_id"], folder["parent_id"] or "", clean_name, folder_id),
            ).fetchone()
            if dup:
                raise RecordsWorkspaceError("FOLDER_ALREADY_EXISTS", "A sibling folder with this name already exists", status=409)
            conn.execute(
                "UPDATE record_folders SET name = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (clean_name, time.time(), folder_id, self.tenant_id),
            )
            conn.commit()
        return self._require_folder(folder_id)

    def move_folder(self, folder_id: str, new_parent_id: Optional[str]) -> Dict[str, Any]:
        folder = self._require_folder(folder_id)
        if folder["kind"] == "system":
            raise RecordsWorkspaceError("SYSTEM_FOLDER_IMMUTABLE", "System folders cannot be moved", status=403)
        if new_parent_id:
            if new_parent_id == folder_id:
                raise RecordsWorkspaceError("INVALID_MOVE", "Cannot move a folder inside itself", status=400)
            target = self._require_folder(new_parent_id, company_id=folder["company_id"])
            # Guard against cycles
            for ancestor in self.breadcrumbs(target["id"]):
                if ancestor["id"] == folder_id:
                    raise RecordsWorkspaceError("INVALID_MOVE", "Cannot move a folder into its own descendant", status=400)
        with db.get_connection() as conn:
            dup = conn.execute(
                "SELECT 1 FROM record_folders WHERE tenant_id = ? AND company_id = ? "
                "AND COALESCE(parent_id, '') = ? AND lower(name) = lower(?) AND id <> ? AND deleted_at IS NULL",
                (self.tenant_id, folder["company_id"], new_parent_id or "", folder["name"], folder_id),
            ).fetchone()
            if dup:
                raise RecordsWorkspaceError("FOLDER_ALREADY_EXISTS", "Target folder already has a subfolder with that name", status=409)
            conn.execute(
                "UPDATE record_folders SET parent_id = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (new_parent_id, time.time(), folder_id, self.tenant_id),
            )
            conn.commit()
        return self._require_folder(folder_id)

    def delete_folder(self, folder_id: str) -> Dict[str, Any]:
        folder = self._require_folder(folder_id)
        if folder["kind"] == "system":
            raise RecordsWorkspaceError("SYSTEM_FOLDER_IMMUTABLE", "System folders cannot be deleted", status=403)
        now = time.time()
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE record_folders SET deleted_at = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (now, now, folder_id, self.tenant_id),
            )
            conn.commit()
        return self._require_folder(folder_id, include_deleted=True)

    def breadcrumbs(self, folder_id: str) -> List[Dict[str, Any]]:
        chain: List[Dict[str, Any]] = []
        seen: set[str] = set()
        cur_id: Optional[str] = folder_id
        while cur_id and cur_id not in seen:
            seen.add(cur_id)
            folder = self._require_folder(cur_id)
            chain.append({"id": folder["id"], "name": folder["name"], "kind": folder["kind"]})
            cur_id = folder.get("parent_id")
        chain.reverse()
        return chain

    # -------------------------------------------------------- upload & storage
    def _validate_record_metadata(self, record_type: str, metadata: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        rtype = str(record_type or "document").strip().lower()
        if rtype not in RECORD_TYPE_SCHEMAS:
            raise RecordsWorkspaceError(
                "VALIDATION_FAILED",
                f"Unsupported record_type '{rtype}'",
                status=422,
                detail={"allowed_types": sorted(RECORD_TYPE_SCHEMAS)},
            )
        clean_meta = dict(metadata or {})
        if rtype == "licence":
            clean_meta.setdefault("issuer", "")
            clean_meta.setdefault("number", "")
            clean_meta.setdefault("issue_date", "")
            clean_meta.setdefault("expiry_date", "")
            clean_meta.setdefault("renewal_reminder_days", [30, 14, 7])
        return rtype, clean_meta

    def _scan_and_store_bytes(
        self,
        *,
        company_id: str,
        doc_id: str,
        version: int,
        filename: str,
        raw_bytes: bytes,
        mime: str,
    ) -> Tuple[str, str, str, int]:
        try:
            clean_fname = validate_single_segment(filename or "file.bin", label="filename")
        except PathSafetyError as exc:
            raise RecordsWorkspaceError("INVALID_PATH", str(exc), status=400)

        max_bytes = _effective_upload_limit_bytes(self.tenant_id, company_id)
        if len(raw_bytes) > max_bytes:
            raise RecordsWorkspaceError(
                "FILE_TOO_LARGE",
                f"File exceeds maximum allowed size ({max_bytes} bytes)",
                status=413,
                detail={"max_bytes": max_bytes, "size_bytes": len(raw_bytes)},
            )

        quota = _storage_quota_bytes(self.tenant_id, company_id)
        used = self.storage_usage(company_id)["used_bytes"]
        if used + len(raw_bytes) > quota:
            raise RecordsWorkspaceError(
                "STORAGE_QUOTA_EXCEEDED",
                "Storage quota exceeded for free/configured plan",
                status=413,
                detail={"used_bytes": used, "quota_bytes": quota},
            )

        storage = resolve_storage_provider()
        probe_res = storage.probe()
        if probe_res.status == PortStatus.NOT_CONFIGURED:
            raise RecordsWorkspaceError(
                "STORAGE_NOT_CONFIGURED",
                probe_res.error or "Object storage is not configured on this host",
                status=503,
                extra={"status": "NOT_CONFIGURED"},
            )

        from core.settings.service import settings_v2_service
        try:
            av_enabled = bool(settings_v2_service.resolve_runtime_value(
                "files_antivirus_enabled",
                tenant_id=self.tenant_id,
                company_id=company_id,
                default=True,
            ))
        except Exception:
            av_enabled = True
        if av_enabled:
            av = resolve_antivirus_provider()
            av_res = av.scan_bytes(raw_bytes, clean_fname)
            verdict = str((av_res.metadata or {}).get("verdict") or "").upper()
            if verdict == "INFECTED":
                raise RecordsWorkspaceError(
                    "ANTIVIRUS_INFECTED",
                    f"Upload refused: virus/malware detected ({av_res.metadata.get('virus_name', 'infected')})",
                    status=422,
                    detail=av_res.metadata,
                )
            if av_res.status == PortStatus.NOT_CONFIGURED:
                raise RecordsWorkspaceError(
                    "ANTIVIRUS_NOT_CONFIGURED",
                    av_res.error or "Antivirus scanner not configured",
                    status=503,
                    extra={"status": "NOT_CONFIGURED"},
                )
            if verdict != "CLEAN" or av_res.status == PortStatus.FAILED:
                raise RecordsWorkspaceError(
                    "ANTIVIRUS_SCAN_FAILED",
                    av_res.error or "Antivirus scan failed",
                    status=503,
                )

        storage_key = validate_relative_key(
            self.tenant_id, company_id, "records", doc_id, f"v{version}", clean_fname
        )
        put_res = storage.put(RECORDS_BUCKET, storage_key, raw_bytes, mime or "application/octet-stream")
        if put_res.status == PortStatus.NOT_CONFIGURED:
            raise RecordsWorkspaceError(
                "STORAGE_NOT_CONFIGURED",
                put_res.error or "Storage not configured",
                status=503,
                extra={"status": "NOT_CONFIGURED"},
            )
        if put_res.status == PortStatus.FAILED:
            raise RecordsWorkspaceError("STORAGE_WRITE_FAILED", put_res.error or "Storage write failed", status=500)

        sha = hashlib.sha256(raw_bytes).hexdigest()
        return storage_key, storage.provider_name, sha, len(raw_bytes)

    def create_document(
        self,
        *,
        company_id: Optional[str] = None,
        folder_id: Optional[str] = None,
        folder_name: Optional[str] = None,
        record_type: str = "document",
        title: str,
        filename: str = "document.txt",
        raw_bytes: bytes = b"",
        mime: str = "application/octet-stream",
        metadata: Optional[Dict[str, Any]] = None,
        classification: str = "INTERNAL",
        created_by: str = "user",
    ) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        if folder_id:
            folder = self._require_folder(folder_id, company_id=cid)
        elif folder_name:
            folder = self.get_system_folder(folder_name, company_id=cid)
        else:
            folder = self.get_system_folder("Operations", company_id=cid)

        rtype, clean_meta = self._validate_record_metadata(record_type, metadata or {})
        clean_title = str(title or filename or "Untitled Record").strip()
        if not clean_title:
            raise RecordsWorkspaceError("VALIDATION_FAILED", "Document title is required", status=422)

        doc_id = f"rdoc_{uuid.uuid4().hex[:12]}"
        ver_id = f"rver_{uuid.uuid4().hex[:12]}"
        storage_key, provider_name, sha, size = self._scan_and_store_bytes(
            company_id=cid,
            doc_id=doc_id,
            version=1,
            filename=filename,
            raw_bytes=raw_bytes,
            mime=mime,
        )
        text = _extract_searchable_text(raw_bytes, mime, filename)
        ret_years = int(RECORD_TYPE_SCHEMAS[rtype]["retention_years"])
        try:
            from core.settings.service import settings_v2_service
            ret_key = (
                "records_retention_years_financial" if rtype in ("invoice", "expense", "receipt", "financial")
                else "records_retention_years_legal" if rtype in ("contract", "legal", "policy")
                else "records_retention_years_hr" if rtype in ("hr", "employee")
                else "records_retention_years_general"
            )
            cfg_years = settings_v2_service.resolve_runtime_value(
                ret_key, tenant_id=self.tenant_id, company_id=cid, default=None
            )
            if cfg_years is not None and int(cfg_years) > 0:
                ret_years = int(cfg_years)
        except Exception:
            pass
        now = time.time()
        retention_until = now + (ret_years * 365 * 86400)

        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO record_documents (
                    id, tenant_id, company_id, folder_id, record_type, title, metadata,
                    current_version, retention_until, classification, content_text,
                    created_by, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    doc_id, self.tenant_id, cid, folder["id"], rtype, clean_title,
                    json.dumps(clean_meta), retention_until, str(classification or "INTERNAL").upper(),
                    text, created_by, now, now,
                ),
            )
            conn.execute(
                """
                INSERT INTO record_versions (
                    id, tenant_id, document_id, version, storage_key, storage_provider,
                    sha256, size, mime, filename, uploaded_by, created_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ver_id, self.tenant_id, doc_id, storage_key, provider_name,
                    sha, size, mime or "application/octet-stream",
                    validate_single_segment(filename or "file.bin", label="filename"),
                    created_by, now,
                ),
            )
            conn.commit()
        return self.get_document(doc_id)

    def add_version(
        self,
        doc_id: str,
        *,
        filename: str,
        raw_bytes: bytes,
        mime: str = "application/octet-stream",
        uploaded_by: str = "user",
    ) -> Dict[str, Any]:
        doc = self.get_document(doc_id)
        for attempt in range(3):
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT COALESCE(MAX(version), 0) AS maxv FROM record_versions WHERE tenant_id = ? AND document_id = ?",
                    (self.tenant_id, doc_id),
                ).fetchone()
            next_ver = int(row["maxv"]) + 1 + attempt
            storage_key, provider_name, sha, size = self._scan_and_store_bytes(
                company_id=doc["company_id"],
                doc_id=doc_id,
                version=next_ver,
                filename=filename,
                raw_bytes=raw_bytes,
                mime=mime,
            )
            ver_id = f"rver_{uuid.uuid4().hex[:12]}"
            now = time.time()
            new_text = _extract_searchable_text(raw_bytes, mime, filename)
            old_text = doc.get("content_text", "") or ""
            text = f"{old_text}\n{new_text}".strip() if (old_text and new_text) else (new_text or old_text)
            clean_fname = validate_single_segment(filename or "file.bin", label="filename")
            with db.get_connection() as conn:
                try:
                    conn.execute(
                        """
                        INSERT INTO record_versions (
                            id, tenant_id, document_id, version, storage_key, storage_provider,
                            sha256, size, mime, filename, uploaded_by, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (ver_id, self.tenant_id, doc_id, next_ver, storage_key, provider_name, sha, size, mime, clean_fname, uploaded_by, now),
                    )
                    conn.execute(
                        "UPDATE record_documents SET current_version = ?, content_text = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                        (next_ver, text, now, doc_id, self.tenant_id),
                    )
                    conn.commit()
                    return self.get_document(doc_id)
                except Exception as exc:
                    conn.rollback()
                    msg = str(exc).lower()
                    if ("unique" in msg or "duplicate" in msg) and attempt < 2:
                        continue
                    raise
        return self.get_document(doc_id)

    def restore_version(self, doc_id: str, target_version: int) -> Dict[str, Any]:
        doc = self.get_document(doc_id)
        with db.get_connection() as conn:
            vrow = conn.execute(
                "SELECT * FROM record_versions WHERE tenant_id = ? AND document_id = ? AND version = ?",
                (self.tenant_id, doc_id, int(target_version)),
            ).fetchone()
            if not vrow:
                raise RecordsWorkspaceError("VERSION_NOT_FOUND", f"Version {target_version} not found", status=404)
            conn.execute(
                "UPDATE record_documents SET current_version = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (int(target_version), time.time(), doc_id, self.tenant_id),
            )
            conn.commit()
        updated = self.get_document(doc_id)
        updated["restored_from"] = int(target_version)
        return updated

    def update_document(
        self,
        doc_id: str,
        *,
        title: Optional[str] = None,
        folder_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        classification: Optional[str] = None,
    ) -> Dict[str, Any]:
        doc = self.get_document(doc_id)
        sets = ["updated_at = ?"]
        params: List[Any] = [time.time()]
        if title is not None:
            clean_title = str(title).strip()
            if not clean_title:
                raise RecordsWorkspaceError("VALIDATION_FAILED", "Title cannot be empty", status=422)
            sets.append("title = ?")
            params.append(clean_title)
        if folder_id is not None:
            target = self._require_folder(folder_id, company_id=doc["company_id"])
            sets.append("folder_id = ?")
            params.append(target["id"])
        if metadata is not None:
            merged = dict(doc.get("metadata") or {})
            merged.update(metadata)
            _, validated = self._validate_record_metadata(doc["record_type"], merged)
            sets.append("metadata = ?")
            params.append(json.dumps(validated))
        if classification is not None:
            sets.append("classification = ?")
            params.append(str(classification).upper())
        params.extend([doc_id, self.tenant_id])
        with db.get_connection() as conn:
            conn.execute(f"UPDATE record_documents SET {', '.join(sets)} WHERE id = ? AND tenant_id = ?", tuple(params))
            conn.commit()
        return self.get_document(doc_id)

    def soft_delete_document(self, doc_id: str) -> Dict[str, Any]:
        doc = self.get_document(doc_id)
        now = time.time()
        ret_until = doc.get("retention_until") or (now + 3 * 365 * 86400)
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE record_documents SET deleted_at = ?, retention_until = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                (now, ret_until, now, doc_id, self.tenant_id),
            )
            conn.commit()
        return self.get_document(doc_id, include_deleted=True)

    def _serialize_doc(self, row: Any, versions: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        item = dict(row)
        try:
            item["metadata"] = json.loads(item.get("metadata") or "{}")
        except Exception:
            item["metadata"] = {}
        item["schema"] = RECORD_TYPE_SCHEMAS.get(item["record_type"], RECORD_TYPE_SCHEMAS["document"])
        if versions is not None:
            item["versions"] = versions
        return item

    def get_document(self, doc_id: str, include_deleted: bool = False) -> Dict[str, Any]:
        sql = "SELECT * FROM record_documents WHERE id = ? AND tenant_id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        with db.get_connection() as conn:
            row = conn.execute(sql, (doc_id, self.tenant_id)).fetchone()
            if not row:
                raise RecordsWorkspaceError("DOCUMENT_NOT_FOUND", "Document not found", status=404)
            vrows = conn.execute(
                "SELECT * FROM record_versions WHERE tenant_id = ? AND document_id = ? ORDER BY version DESC",
                (self.tenant_id, doc_id),
            ).fetchall()
        doc = self._serialize_doc(row, [dict(v) for v in vrows])
        try:
            doc["breadcrumbs"] = self.breadcrumbs(doc["folder_id"])
        except Exception:
            doc["breadcrumbs"] = []
        return doc

    def search_documents(
        self,
        *,
        company_id: Optional[str] = None,
        folder_id: Optional[str] = None,
        record_type: Optional[str] = None,
        q: Optional[str] = None,
        include_deleted: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        sql = "SELECT * FROM record_documents WHERE tenant_id = ? AND company_id = ?"
        params: List[Any] = [self.tenant_id, cid]
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        if folder_id:
            sql += " AND folder_id = ?"
            params.append(folder_id)
        if record_type and record_type.lower() != "all":
            sql += " AND record_type = ?"
            params.append(record_type.lower())
        if q and q.strip():
            like = f"%{q.strip()}%"
            sql += " AND (title LIKE ? OR record_type LIKE ? OR content_text LIKE ? OR metadata LIKE ?)"
            params.extend([like, like, like, like])
        count_sql = sql.replace("SELECT *", "SELECT COUNT(*)", 1)
        with db.get_connection() as conn:
            total = int(conn.execute(count_sql, tuple(params)).fetchone()[0])
            sql += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
            rows = conn.execute(sql, tuple(params + [limit, offset])).fetchall()
        docs = [self._serialize_doc(r) for r in rows]
        return {"documents": docs, "total": total, "limit": limit, "offset": offset}

    def download_document(self, doc_id: str, version: Optional[int] = None) -> Tuple[bytes, str, str, str]:
        doc = self.get_document(doc_id)
        ver = int(version or doc["current_version"])
        with db.get_connection() as conn:
            vrow = conn.execute(
                "SELECT * FROM record_versions WHERE tenant_id = ? AND document_id = ? AND version = ?",
                (self.tenant_id, doc_id, ver),
            ).fetchone()
        if not vrow:
            raise RecordsWorkspaceError("VERSION_NOT_FOUND", f"Version {ver} not found", status=404)
        vdict = dict(vrow)
        if vdict["storage_provider"] == "metadata_only":
            raw = (doc.get("content_text") or json.dumps(doc.get("metadata") or {})).encode("utf-8")
            return raw, vdict["mime"], vdict["filename"] or "record.json", hashlib.sha256(raw).hexdigest()

        storage = resolve_storage_provider()
        res, raw = storage.get(RECORDS_BUCKET, vdict["storage_key"])
        if res.status == PortStatus.NOT_CONFIGURED:
            raise RecordsWorkspaceError("STORAGE_NOT_CONFIGURED", res.error or "Storage not configured", status=503, extra={"status": "NOT_CONFIGURED"})
        if res.status == PortStatus.FAILED or raw is None:
            raise RecordsWorkspaceError("DOCUMENT_BYTES_MISSING", res.error or "Stored bytes unavailable", status=404)
        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != vdict["sha256"]:
            raise RecordsWorkspaceError("INTEGRITY_MISMATCH", "Checksum verification failed on download", status=500)
        return raw, vdict["mime"], vdict["filename"] or f"{doc['title']}.bin", actual_sha

    def preview_document(self, doc_id: str, version: Optional[int] = None) -> Dict[str, Any]:
        doc = self.get_document(doc_id)
        raw, mime, filename, sha = self.download_document(doc_id, version=version)
        m = (mime or "").lower()
        preview_kind = "download"
        text_preview = None
        if m.startswith("text/") or m == "application/json":
            preview_kind = "text"
            text_preview = raw[:32768].decode("utf-8", errors="replace")
        elif m == "application/pdf":
            preview_kind = "pdf"
            text_preview = _extract_searchable_text(raw, mime, filename)
        elif m.startswith("image/"):
            preview_kind = "image"
        return {
            "document_id": doc_id,
            "version": int(version or doc["current_version"]),
            "filename": filename,
            "mime": mime,
            "sha256": sha,
            "size": len(raw),
            "preview_kind": preview_kind,
            "text_preview": text_preview,
        }

    def storage_usage(self, company_id: Optional[str] = None) -> Dict[str, Any]:
        cid = self._clean_cid(company_id)
        with db.get_connection() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(v.size), 0) AS used
                FROM record_versions v
                JOIN record_documents d ON d.id = v.document_id
                WHERE v.tenant_id = ? AND d.company_id = ?
                """,
                (self.tenant_id, cid),
            ).fetchone()
        used = int(row["used"]) if row else 0
        limit_bytes = _storage_quota_bytes()
        storage = resolve_storage_provider()
        probe = storage.probe()
        return {
            "used_bytes": used,
            "limit_bytes": limit_bytes,
            "percent_used": round((used / limit_bytes) * 100.0, 2) if limit_bytes > 0 else 0.0,
            "provider": storage.provider_name,
            "provider_status": probe.status.value,
            "max_upload_bytes": _effective_upload_limit_bytes(self.tenant_id),
        }

    # ------------------------------------------------------------ auto-filing
    def auto_file_system_record(
        self,
        *,
        company_id: Optional[str],
        system_folder_name: str,
        record_type: str,
        title: str,
        payload: Dict[str, Any],
        filename: str,
        created_by: str = "agent",
        classification: str = "INTERNAL",
        content_bytes: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        """Auto-file an operational artifact into its designated system folder.

        When an external object store is configured (or test/local dev mode),
        writes bytes via `create_document`; otherwise stores an indexed metadata
        entry marked `storage_provider='metadata_only'` without faking storage.
        """
        cid = self._clean_cid(company_id)
        storage = resolve_storage_provider()
        raw = content_bytes if content_bytes is not None else json.dumps(payload, indent=2, default=str).encode("utf-8")
        mime = "application/json" if content_bytes is None else "application/octet-stream"
        if storage.probe().status != PortStatus.NOT_CONFIGURED:
            return self.create_document(
                company_id=cid,
                folder_name=system_folder_name,
                record_type=record_type,
                title=title,
                filename=filename,
                raw_bytes=raw,
                mime=mime,
                metadata=payload,
                classification=classification,
                created_by=created_by,
            )

        # Honest fallback when storage isn't configured (never claims external storage)
        folder = self.get_system_folder(system_folder_name, company_id=cid)
        rtype, clean_meta = self._validate_record_metadata(record_type, payload)
        doc_id = f"rdoc_{uuid.uuid4().hex[:12]}"
        ver_id = f"rver_{uuid.uuid4().hex[:12]}"
        now = time.time()
        ret_years = int(RECORD_TYPE_SCHEMAS[rtype]["retention_years"])
        text = _extract_searchable_text(raw, mime, filename)
        sha = hashlib.sha256(raw).hexdigest()
        clean_fname = validate_single_segment(filename, label="filename")
        storage_key = validate_relative_key(self.tenant_id, cid, "records", doc_id, "v1", clean_fname)
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO record_documents (
                    id, tenant_id, company_id, folder_id, record_type, title, metadata,
                    current_version, retention_until, classification, content_text,
                    created_by, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    doc_id, self.tenant_id, cid, folder["id"], rtype, title,
                    json.dumps(clean_meta), now + (ret_years * 365 * 86400),
                    classification, text, created_by, now, now,
                ),
            )
            conn.execute(
                """
                INSERT INTO record_versions (
                    id, tenant_id, document_id, version, storage_key, storage_provider,
                    sha256, size, mime, filename, uploaded_by, created_at
                ) VALUES (?, ?, ?, 1, ?, 'metadata_only', ?, ?, ?, ?, ?, ?)
                """,
                (ver_id, self.tenant_id, doc_id, storage_key, sha, len(raw), mime, clean_fname, created_by, now),
            )
            conn.commit()
        return self.get_document(doc_id)


def _ensure_auto_file_retry_table(conn) -> None:
    if db.is_postgresql():
        return
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auto_file_retry_queue (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            company_id TEXT NOT NULL,
            system_folder_name TEXT NOT NULL,
            record_type TEXT NOT NULL,
            title TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            filename TEXT NOT NULL,
            created_by TEXT NOT NULL,
            content_base64 TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'PENDING',
            last_error TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )


def _enqueue_auto_file_retry(
    *,
    tenant_id: str,
    company_id: str,
    system_folder_name: str,
    record_type: str,
    title: str,
    payload: Dict[str, Any],
    filename: str,
    created_by: str,
    content_bytes: Optional[bytes],
    error: str,
) -> Optional[str]:
    retry_id = f"afr_{uuid.uuid4().hex[:12]}"
    now = time.time()
    try:
        with db_tenant_scope(tenant_id):
            with db.get_connection() as conn:
                _ensure_auto_file_retry_table(conn)
                conn.execute(
                    """
                    INSERT INTO auto_file_retry_queue (
                        id, tenant_id, company_id, system_folder_name, record_type,
                        title, payload_json, filename, created_by, content_base64,
                        attempts, status, last_error, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'PENDING', ?, ?, ?)
                    """,
                    (
                        retry_id,
                        tenant_id,
                        company_id,
                        system_folder_name,
                        record_type,
                        title,
                        json.dumps(payload or {}, default=str, sort_keys=True),
                        filename,
                        created_by,
                        base64.b64encode(content_bytes).decode("ascii") if content_bytes else None,
                        error,
                        now,
                        now,
                    ),
                )
                conn.commit()
        return retry_id
    except Exception:
        logger.exception(
            "auto-file retry enqueue failed tenant=%s company=%s title=%s",
            tenant_id, company_id, title,
        )
        return None


def auto_file_record(
    tenant_id: str,
    company_id: Optional[str],
    system_folder_name: str,
    record_type: str,
    title: str,
    payload: Dict[str, Any],
    filename: str = "record.json",
    created_by: str = "agent",
    content_bytes: Optional[bytes] = None,
) -> Optional[Dict[str, Any]]:
    """Safe wrapper called by missions, reports, SOPs, decisions, evidence & exports."""
    try:
        with db_tenant_scope(tenant_id, company_id or "comp_primary"):
            svc = RecordFolderService(tenant_id, company_id=company_id or "comp_primary")
            return svc.auto_file_system_record(
                company_id=company_id or "comp_primary",
                system_folder_name=system_folder_name,
                record_type=record_type,
                title=title,
                payload=payload,
                filename=filename,
                created_by=created_by,
                content_bytes=content_bytes,
            )
    except Exception as exc:
        logger.exception(
            "auto-file failed tenant=%s company=%s folder=%s type=%s title=%s",
            tenant_id, company_id, system_folder_name, record_type, title,
        )
        _enqueue_auto_file_retry(
            tenant_id=tenant_id,
            company_id=company_id or "comp_primary",
            system_folder_name=system_folder_name,
            record_type=record_type,
            title=title,
            payload=payload,
            filename=filename,
            created_by=created_by,
            content_bytes=content_bytes,
            error=str(exc),
        )
        return None


def _decode_upload_payload(body: Dict[str, Any]) -> Tuple[bytes, str, str]:
    import base64

    filename = str(body.get("filename") or body.get("name") or "file.bin")
    mime = str(body.get("mime") or body.get("content_type") or "application/octet-stream")
    b64 = body.get("content_base64")
    if b64 is not None:
        try:
            raw = base64.b64decode(str(b64), validate=True)
        except Exception as exc:
            raise RecordsWorkspaceError("INVALID_BASE64", f"Invalid base64 upload payload: {exc}", status=400)
        return raw, mime, filename
    text = body.get("content")
    if text is not None:
        return str(text).encode("utf-8"), mime or "text/plain", filename
    raise RecordsWorkspaceError("VALIDATION_FAILED", "content_base64 or content is required", status=422)


def handle_records_workspace_http(
    method: str,
    path: str,
    query_params: Dict[str, List[str]],
    body: Optional[Dict[str, Any]],
    auth_context: Optional[Dict[str, Any]],
    tenant_id: str,
    default_company_id: str,
) -> Optional[Tuple[int, str, Any]]:
    """Dispatch ``/api/records/folders*``, ``/api/records/documents*``, ``/api/records/storage-usage``.

    Returns ``(status, kind, payload)`` where ``kind`` is ``'json'`` or ``'bytes'``,
    or ``None`` if the path belongs to legacy endpoints.
    """
    prefixes = ("/api/records/folders", "/api/records/documents", "/api/records/storage-usage")
    if not any(path == p or path.startswith(p + "/") for p in prefixes):
        return None

    q = query_params or {}
    data = body if isinstance(body, dict) else {}
    req_cid = (q.get("company_id") or [None])[0] or data.get("company_id") or default_company_id or "comp_primary"
    actor_id = str((auth_context or {}).get("user_id") or "user")
    actor_role = str((auth_context or {}).get("role") or "").upper()
    actor_label = "agent" if str((auth_context or {}).get("principal_type") or "").upper() in ("AI_EMPLOYEE", "AGENT", "SYSTEM_AGENT") else actor_id
    m = method.upper()

    allowed_write_roles = {"OWNER", "ADMIN", "GLOBAL_ADMIN", "CEO", "MANAGER", "OPERATOR", "EDITOR", "USER", "AI_EMPLOYEE", "AGENT", "SYSTEM_AGENT"}
    if m in ("POST", "PATCH", "PUT", "DELETE") and actor_role not in allowed_write_roles:
        return 403, "json", {"error": "Insufficient role to modify records", "code": "FORBIDDEN"}

    explicit_cid = (q.get("company_id") or [None])[0] or data.get("company_id")
    if explicit_cid:
        with db.get_connection() as conn:
            own_comp = conn.execute(
                "SELECT 1 FROM companies WHERE company_id = ? AND tenant_id = ? AND status <> 'DELETED'",
                (explicit_cid, tenant_id),
            ).fetchone()
            any_for_id = conn.execute("SELECT 1 FROM companies WHERE company_id = ?", (explicit_cid,)).fetchone()
        if not own_comp and (any_for_id or explicit_cid != default_company_id):
            return 404, "json", {"error": "Company not found in tenant", "code": "COMPANY_NOT_FOUND"}

    try:
        svc = RecordFolderService(tenant_id, company_id=req_cid)
    except PathSafetyError as exc:
        return 400, "json", {"error": str(exc), "code": exc.code}
    except RuntimeError as exc:
        msg = str(exc)
        if "migration 0045" in msg or "record tables are missing" in msg.lower():
            return 503, "json", {
                "error": "SCHEMA_NOT_READY",
                "code": "SCHEMA_NOT_READY",
                "detail": msg,
            }
        raise

    scope = db_tenant_scope(tenant_id, req_cid)
    scope.__enter__()
    try:
        if path == "/api/records/storage-usage" and m == "GET":
            return 200, "json", svc.storage_usage(req_cid)

        # ---- folders ----
        if path == "/api/records/folders":
            if m == "GET":
                return 200, "json", svc.list_folders(req_cid)
            if m == "POST":
                folder = svc.create_folder(
                    data.get("name", ""),
                    company_id=req_cid,
                    parent_id=data.get("parent_id"),
                    created_by=actor_label,
                )
                return 201, "json", {"folder": folder}
            return 405, "json", {"error": "Method not allowed", "code": "METHOD_NOT_ALLOWED"}

        if path.startswith("/api/records/folders/"):
            segs = [s for s in path[len("/api/records/folders/"):].split("/") if s]
            if len(segs) == 2 and segs[1] == "breadcrumbs" and m == "GET":
                return 200, "json", {"breadcrumbs": svc.breadcrumbs(segs[0])}
            if len(segs) == 1:
                fid = segs[0]
                if m in ("PATCH", "PUT"):
                    if "name" in data and data["name"] is not None:
                        folder = svc.rename_folder(fid, data["name"])
                    elif "parent_id" in data:
                        folder = svc.move_folder(fid, data.get("parent_id"))
                    else:
                        raise RecordsWorkspaceError("VALIDATION_FAILED", "Provide name or parent_id", status=422)
                    return 200, "json", {"folder": folder}
                if m == "DELETE":
                    return 200, "json", {"folder": svc.delete_folder(fid)}
            return 404, "json", {"error": "Folder route not found", "code": "NOT_FOUND"}

        # ---- documents ----
        if path == "/api/records/documents":
            if m == "GET":
                res = svc.search_documents(
                    company_id=req_cid,
                    folder_id=(q.get("folder_id") or [None])[0],
                    record_type=(q.get("record_type") or [None])[0],
                    q=(q.get("q") or [None])[0],
                    include_deleted=str((q.get("include_deleted") or ["0"])[0]).lower() in ("1", "true"),
                    limit=int((q.get("limit") or ["100"])[0]),
                    offset=int((q.get("offset") or ["0"])[0]),
                )
                return 200, "json", res
            if m == "POST":
                raw_bytes, mime, filename = _decode_upload_payload(data)
                doc = svc.create_document(
                    company_id=req_cid,
                    folder_id=data.get("folder_id"),
                    folder_name=data.get("folder_name"),
                    record_type=str(data.get("record_type") or "document"),
                    title=str(data.get("title") or filename),
                    filename=filename,
                    raw_bytes=raw_bytes,
                    mime=mime,
                    metadata=data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                    classification=str(data.get("classification") or "INTERNAL"),
                    created_by=actor_label,
                )
                return 201, "json", {"document": doc}
            return 405, "json", {"error": "Method not allowed", "code": "METHOD_NOT_ALLOWED"}

        if path.startswith("/api/records/documents/"):
            segs = [s for s in path[len("/api/records/documents/"):].split("/") if s]
            if not segs:
                return 404, "json", {"error": "Not found"}
            doc_id = segs[0]
            if len(segs) == 1:
                if m == "GET":
                    inc = str((q.get("include_deleted") or ["0"])[0]).lower() in ("1", "true")
                    return 200, "json", {"document": svc.get_document(doc_id, include_deleted=inc)}
                if m in ("PATCH", "PUT"):
                    doc = svc.update_document(
                        doc_id,
                        title=data.get("title"),
                        folder_id=data.get("folder_id"),
                        metadata=data.get("metadata") if isinstance(data.get("metadata"), dict) else None,
                        classification=data.get("classification"),
                    )
                    return 200, "json", {"document": doc}
                if m == "DELETE":
                    return 200, "json", {"document": svc.soft_delete_document(doc_id)}
            elif len(segs) == 2 and segs[1] == "download" and m == "GET":
                ver = int((q.get("version") or [0])[0]) or None
                raw_b, mime, fname, _ = svc.download_document(doc_id, version=ver)
                return 200, "bytes", (raw_b, fname, mime)
            elif len(segs) == 2 and segs[1] == "preview" and m == "GET":
                ver = int((q.get("version") or [0])[0]) or None
                return 200, "json", svc.preview_document(doc_id, version=ver)
            elif len(segs) == 2 and segs[1] == "versions" and m == "POST":
                raw_bytes, mime, filename = _decode_upload_payload(data)
                doc = svc.add_version(doc_id, filename=filename, raw_bytes=raw_bytes, mime=mime, uploaded_by=actor_label)
                return 201, "json", {"document": doc}
            elif len(segs) == 4 and segs[1] == "versions" and segs[3] == "restore" and m == "POST":
                doc = svc.restore_version(doc_id, int(segs[2]))
                return 200, "json", {"document": doc}
            return 404, "json", {"error": "Document route not found", "code": "NOT_FOUND"}

    except RecordsWorkspaceError as exc:
        return exc.status, "json", exc.to_dict()
    except PathSafetyError as exc:
        return 400, "json", {"error": str(exc), "code": exc.code}
    finally:
        scope.__exit__(None, None, None)
    return 404, "json", {"error": "Not found"}

