"""Editable Company Profile Sections (Prompt 02 R3).

Manages:
- Legal & registration (masked tax IDs; raw encrypted via settings_vault)
- Licences & permits (file uploaded to Records -> Legal and licences, 30/14/7d reminders)
- Locations
- Websites (multiple with purpose + honest HTTP reachability check)
- Social & marketing accounts (autonomy gate on `co_worker_posts`; secrets in settings_vault)
- Brand assets (logo/files uploaded to Records -> Company profile)
- Tools & systems in use
- Field-level audit history (`company_profile_history`) & AI CEO re-plan events (`company_ceo_events`)
"""

from __future__ import annotations

import base64
import datetime
import http.client
import ipaddress
import json
import os
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.db import db

ALLOWED_SOCIAL_ACCESS_MODES = {"read_only", "co_worker_drafts", "co_worker_posts"}
ALLOWED_WEBSITE_PURPOSES = {"main_site", "booking", "shop", "blog", "support", "other"}
REMINDER_WINDOWS_DAYS = [30, 14, 7]
AUTONOMY_RANK = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}

_PROFILE_LOCK = threading.Lock()
_ENSURED_KEYS: set[str] = set()


class CompanyProfileError(Exception):
    def __init__(self, code: str, message: str, status: int = 422, detail: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail


def mask_sensitive(value: Optional[str]) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) < 8:
        return "****"
    return ("*" * min(8, len(s) - 4)) + s[-4:]


def ensure_profile_tables(conn) -> None:
    key = f"{getattr(db, 'dialect', 'sqlite')}|{getattr(db, 'db_path', '')}|{id(db)}"
    if key in _ENSURED_KEYS:
        return
    with _PROFILE_LOCK:
        if key in _ENSURED_KEYS:
            return
        if not db.pg_tables_ready(conn, "company_profile_sections", "company_licences", "company_ceo_events"):
            if db.is_postgresql():
                raise RuntimeError(
                    "PostgreSQL company profile tables are missing; apply migration 0045 before serving profiles"
                )
            stmts = [
                """
                CREATE TABLE IF NOT EXISTS secrets (
                    secret_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT,
                    scope_type TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    ciphertext TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    last4 TEXT NOT NULL DEFAULT '',
                    created_by TEXT,
                    created_at REAL NOT NULL,
                    rotated_at REAL,
                    last_used_at REAL,
                    version INTEGER NOT NULL DEFAULT 1
                )
                """,
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_secrets_scope_name ON secrets (scope_type, scope_id, name)",
                """
                CREATE TABLE IF NOT EXISTS company_profile_sections (
                    company_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    legal_json TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_licences (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    licence_type TEXT NOT NULL,
                    number TEXT NOT NULL DEFAULT '',
                    issuer TEXT NOT NULL DEFAULT '',
                    issue_date TEXT NOT NULL DEFAULT '',
                    expiry_date TEXT NOT NULL DEFAULT '',
                    record_document_id TEXT,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    reminders_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                "CREATE INDEX IF NOT EXISTS idx_company_licences_tenant ON company_licences(tenant_id, company_id, expiry_date)",
                """
                CREATE TABLE IF NOT EXISTS company_locations (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL,
                    location_type TEXT NOT NULL DEFAULT 'HEAD_OFFICE',
                    contact TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_websites (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    url TEXT NOT NULL,
                    purpose TEXT NOT NULL DEFAULT 'main_site',
                    reachability_status TEXT NOT NULL DEFAULT 'UNCHECKED',
                    http_status INTEGER,
                    last_checked_at REAL,
                    error_detail TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_social_accounts (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    handle TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    access_mode TEXT NOT NULL DEFAULT 'read_only',
                    secret_ref TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_brand_assets (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    asset_kind TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    value_text TEXT NOT NULL DEFAULT '',
                    record_document_id TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_tools (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    purpose TEXT NOT NULL DEFAULT '',
                    owner TEXT NOT NULL DEFAULT '',
                    link TEXT NOT NULL DEFAULT '',
                    secret_ref TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS company_profile_history (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    section TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    field_name TEXT NOT NULL,
                    old_value TEXT,
                    new_value TEXT,
                    created_at REAL NOT NULL
                )
                """,
                "CREATE INDEX IF NOT EXISTS idx_company_profile_history_tenant ON company_profile_history(tenant_id, company_id, created_at)",
                """
                CREATE TABLE IF NOT EXISTS company_ceo_events (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    changed_fields_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'PENDING_REPLAN',
                    created_at REAL NOT NULL
                )
                """,
                "CREATE INDEX IF NOT EXISTS idx_company_ceo_events_tenant ON company_ceo_events(tenant_id, company_id, created_at)",
            ]
            for s in stmts:
                conn.execute(s)
            conn.commit()
        _ENSURED_KEYS.add(key)


def _store_secret(conn, tenant_id: str, company_id: str, label: str, plaintext: str, actor_id: str) -> str:
    from core.settings.models import ScopeType
    from core.settings.secrets import settings_vault

    secret_name = f"company_{label}_{uuid.uuid4().hex[:8]}"
    ref = settings_vault.put(
        conn,
        tenant_id=tenant_id,
        company_id=company_id,
        scope_type=ScopeType.COMPANY,
        scope_id=company_id,
        name=secret_name,
        value=plaintext,
        created_by=actor_id,
        commit=False,
    )
    return f"vault:{ref.scope_type.value}:{ref.scope_id}:{ref.name}"


_LOOPBACK_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def _resolve_and_validate_target(url_str: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Resolves a target URL once and validates every returned IP before connecting.

    - In staging/production or outside ``ZONATA_TEST_MODE=1``, rejects all non-global IPs
      including loopback.
    - Even in ``ZONATA_TEST_MODE=1``, only literal loopback hostnames resolving strictly to
      loopback addresses are permitted; private, link-local, CGNAT, and reserved ranges
      (such as cloud metadata 169.254.169.254 / 100.100.100.200) are always rejected.
    - Returns the pinned IP so the caller connects directly without a second DNS lookup
      (preventing DNS rebinding TOCTOU).
    """
    parsed = urllib.parse.urlparse(str(url_str or "").strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return "INVALID_URL", None
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "INVALID_URL", None
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return "INVALID_URL", None

    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
    is_staging_or_prod = app_env in ("staging", "production", "prod")
    allow_test_loopback = (
        os.environ.get("ZONATA_TEST_MODE") == "1"
        and not is_staging_or_prod
        and host in _LOOPBACK_TEST_HOSTS
    )

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception:
        return "DNS_RESOLUTION_FAILED", None
    if not infos:
        return "DNS_RESOLUTION_FAILED", None

    validated_ips: List[str] = []
    for _, _, _, _, sockaddr in infos:
        ip_raw = sockaddr[0].split("%", 1)[0]
        try:
            addr = ipaddress.ip_address(ip_raw)
        except ValueError:
            return "BLOCKED_PRIVATE_HOST", None
        if addr.is_loopback:
            if not allow_test_loopback:
                return "BLOCKED_PRIVATE_HOST", None
        elif not addr.is_global:
            return "BLOCKED_PRIVATE_HOST", None
        validated_ips.append(str(addr))

    if not validated_ips:
        return "DNS_RESOLUTION_FAILED", None

    path_query = parsed.path or "/"
    if parsed.query:
        path_query = f"{path_query}?{parsed.query}"
    return None, {
        "scheme": scheme,
        "host": host,
        "netloc": parsed.netloc,
        "port": port,
        "path_query": path_query,
        "pinned_ip": validated_ips[0],
        "validated_ips": validated_ips,
    }


def _validate_public_target(url_str: str) -> Optional[str]:
    err_code, _ = _resolve_and_validate_target(url_str)
    return err_code


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection whose TCP socket connects strictly to a pre-validated IP."""

    def __init__(self, pinned_ip: str, host_header: str, port: int, timeout: float = 5.0):
        super().__init__(host_header, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection whose TCP socket connects strictly to a pre-validated IP while verifying TLS SNI."""

    def __init__(self, pinned_ip: str, sni_host: str, port: int, timeout: float = 5.0):
        ctx = ssl.create_default_context()
        super().__init__(sni_host, port=port, timeout=timeout, context=ctx)
        self._pinned_ip = pinned_ip
        self._sni_host = sni_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self.sock = raw_sock
            self._tunnel()
            server_hostname = self._tunnel_host
        else:
            server_hostname = self._sni_host
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=server_hostname)


def _open_pinned_request(target: Dict[str, Any], method: str) -> http.client.HTTPResponse:
    conn: http.client.HTTPConnection
    if target["scheme"] == "https":
        conn = _PinnedHTTPSConnection(target["pinned_ip"], target["host"], target["port"], timeout=5.0)
    else:
        conn = _PinnedHTTPConnection(target["pinned_ip"], target["host"], target["port"], timeout=5.0)
    try:
        conn.request(
            method,
            target["path_query"],
            headers={
                "Host": target["netloc"],
                "User-Agent": "ZONATA-SiteCheck/1.0",
                "Connection": "close",
            },
        )
        return conn.getresponse()
    except Exception:
        conn.close()
        raise


def check_website_reachability(url: str) -> Dict[str, Any]:
    now = time.time()
    max_redirects = 3
    for method in ("HEAD", "GET"):
        current_url = str(url or "").strip()
        redirects_followed = 0
        while True:
            err_code, target = _resolve_and_validate_target(current_url)
            if err_code or not target:
                return {
                    "reachability_status": err_code or "BLOCKED_PRIVATE_HOST",
                    "http_status": None,
                    "last_checked_at": now,
                    "error_detail": "Invalid URL or blocked non-public target",
                }
            try:
                resp = _open_pinned_request(target, method)
                try:
                    code = int(resp.status)
                    location = resp.getheader("Location")
                finally:
                    resp.close()
            except Exception as exc:
                return {
                    "reachability_status": "UNREACHABLE",
                    "http_status": None,
                    "last_checked_at": now,
                    "error_detail": type(exc).__name__,
                }

            if code in _REDIRECT_STATUSES and location:
                if redirects_followed >= max_redirects:
                    return {
                        "reachability_status": "UNREACHABLE",
                        "http_status": code,
                        "last_checked_at": now,
                        "error_detail": "Too many redirects",
                    }
                current_url = urllib.parse.urljoin(current_url, location)
                redirects_followed += 1
                continue

            if code == 405 and method == "HEAD":
                break

            if code >= 400:
                status_label = "REACHABLE" if code in (401, 403) else "HTTP_ERROR"
                return {
                    "reachability_status": status_label,
                    "http_status": code,
                    "last_checked_at": now,
                    "error_detail": f"HTTP {code}",
                }

            return {
                "reachability_status": "REACHABLE",
                "http_status": code,
                "last_checked_at": now,
                "error_detail": None,
            }
    return {"reachability_status": "UNREACHABLE", "http_status": None, "last_checked_at": now, "error_detail": "Check failed"}


def assert_coworker_posts_autonomy(tenant_id: str, company_id: str) -> None:
    """Require AutonomyLadder level >= A2 before permitting `co_worker_posts`."""
    from core.autonomy_ladder import AutonomyLadder

    ladder = AutonomyLadder()
    max_rank = AUTONOMY_RANK.get(ladder.current(tenant_id, "company_coworker"), 0)
    if max_rank < 2:
        with db.get_connection() as conn:
            try:
                rows = conn.execute(
                    "SELECT level_code FROM autonomy_ladder_state WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchall()
                for r in rows:
                    max_rank = max(max_rank, AUTONOMY_RANK.get(str(r["level_code"]).upper(), 0))
            except Exception:
                pass
    if max_rank < 2:
        raise CompanyProfileError(
            "AUTONOMY_REQUIRED",
            "Social mode 'co_worker_posts' requires autonomy level A2 or higher.",
            status=403,
            detail={"required_level": "A2"},
        )


def _compute_reminders(expiry_date: str) -> Tuple[List[int], List[Dict[str, Any]]]:
    days_list = list(REMINDER_WINDOWS_DAYS)
    reminders: List[Dict[str, Any]] = []
    if expiry_date:
        try:
            exp = datetime.date.fromisoformat(str(expiry_date).strip()[:10])
            for d in days_list:
                reminders.append({
                    "days_before": d,
                    "remind_on": (exp - datetime.timedelta(days=d)).isoformat(),
                    "status": "SCHEDULED",
                })
        except ValueError:
            pass
    return days_list, reminders


def _upload_profile_file(
    *,
    tenant_id: str,
    company_id: str,
    folder_name: str,
    record_type: str,
    title: str,
    file_obj: Dict[str, Any],
    metadata: Dict[str, Any],
    actor_id: str,
) -> Optional[str]:
    if not isinstance(file_obj, dict) or not (file_obj.get("content_base64") or file_obj.get("content")):
        return file_obj.get("record_document_id") if isinstance(file_obj, dict) else None
    from core.records_workspace import RecordFolderService

    svc = RecordFolderService(tenant_id, company_id)
    if file_obj.get("content_base64"):
        raw = base64.b64decode(str(file_obj["content_base64"]), validate=True)
    else:
        raw = str(file_obj["content"]).encode("utf-8")
    doc = svc.create_document(
        company_id=company_id,
        folder_name=folder_name,
        record_type=record_type,
        title=title,
        filename=str(file_obj.get("filename") or "attachment.bin"),
        raw_bytes=raw,
        mime=str(file_obj.get("mime") or "application/octet-stream"),
        metadata=metadata,
        created_by=actor_id,
    )
    return doc["id"]


def read_profile_sections(tenant_id: str, company_id: str) -> Dict[str, Any]:
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        legal_row = conn.execute(
            "SELECT legal_json FROM company_profile_sections WHERE company_id = ? AND tenant_id = ?",
            (company_id, tenant_id),
        ).fetchone()
        legal = {}
        if legal_row and legal_row["legal_json"]:
            try:
                legal = json.loads(legal_row["legal_json"])
            except Exception:
                legal = {}
        licences = []
        for r in conn.execute(
            "SELECT * FROM company_licences WHERE tenant_id = ? AND company_id = ? ORDER BY expiry_date ASC, created_at ASC",
            (tenant_id, company_id),
        ).fetchall():
            item = dict(r)
            try:
                rems = json.loads(item.get("reminders_json") or "[]")
            except Exception:
                rems = []
            item["reminders"] = rems
            item["reminders_days"] = [x.get("days_before") for x in rems if isinstance(x, dict)]
            licences.append(item)

        locations = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM company_locations WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
                (tenant_id, company_id),
            ).fetchall()
        ]
        websites = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM company_websites WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
                (tenant_id, company_id),
            ).fetchall()
        ]
        social = [
            dict(r)
            for r in conn.execute(
                "SELECT id, tenant_id, company_id, platform, handle, url, access_mode, secret_ref, created_at, updated_at "
                "FROM company_social_accounts WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
                (tenant_id, company_id),
            ).fetchall()
        ]
        brand_assets = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM company_brand_assets WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
                (tenant_id, company_id),
            ).fetchall()
        ]
        tools = [
            dict(r)
            for r in conn.execute(
                "SELECT id, tenant_id, company_id, name, purpose, owner, link, secret_ref, created_at, updated_at "
                "FROM company_tools WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
                (tenant_id, company_id),
            ).fetchall()
        ]
    return {
        "legal": legal,
        "licences": licences,
        "locations": locations,
        "websites": websites,
        "social_accounts": social,
        "brand_assets": brand_assets,
        "tools": tools,
    }


def apply_profile_sections(
    *,
    tenant_id: str,
    company_id: str,
    actor_id: str,
    payload: Dict[str, Any],
) -> List[str]:
    """Validate, store, audit-log, and emit CEO events for extended company profile sections."""
    section_keys = ("legal", "licences", "locations", "websites", "social_accounts", "brand_assets", "tools")
    present = [k for k in section_keys if k in payload and payload[k] is not None]
    if not present:
        return []

    # Pre-validate autonomy BEFORE mutating any section
    if "social_accounts" in present:
        for acct in payload.get("social_accounts") or []:
            if not isinstance(acct, dict):
                continue
            mode = str(acct.get("access_mode") or "read_only").strip().lower()
            if mode not in ALLOWED_SOCIAL_ACCESS_MODES:
                raise CompanyProfileError(
                    "INVALID_SOCIAL_ACCESS_MODE",
                    f"Unsupported social access_mode '{mode}'",
                    status=422,
                )
            if mode == "co_worker_posts":
                assert_coworker_posts_autonomy(tenant_id, company_id)

    before = read_profile_sections(tenant_id, company_id)
    now = time.time()
    history_entries: List[Tuple[str, str, str, str]] = []

    # Pre-upload files and run external URL checks BEFORE opening the DB write lock
    prepared_licence_docs: Dict[int, Optional[str]] = {}
    if "licences" in present and isinstance(payload["licences"], list):
        for idx, lic in enumerate(payload["licences"]):
            if not isinstance(lic, dict):
                continue
            doc_id = lic.get("record_document_id")
            if isinstance(lic.get("file"), dict):
                ltype = str(lic.get("licence_type") or lic.get("type") or "Licence").strip()[:120]
                number = str(lic.get("number") or "").strip()[:120]
                doc_id = _upload_profile_file(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    folder_name="Legal and licences",
                    record_type="licence",
                    title=f"{ltype} ({number or 'Licence'})",
                    file_obj=lic["file"],
                    metadata={
                        "issuer": str(lic.get("issuer") or "").strip()[:160],
                        "number": number,
                        "issue_date": str(lic.get("issue_date") or "").strip()[:32],
                        "expiry_date": str(lic.get("expiry_date") or "").strip()[:32],
                        "renewal_reminder_days": list(REMINDER_WINDOWS_DAYS),
                    },
                    actor_id=actor_id,
                )
            prepared_licence_docs[idx] = doc_id

    prepared_brand_docs: Dict[int, Optional[str]] = {}
    if "brand_assets" in present and isinstance(payload["brand_assets"], list):
        for idx, asset in enumerate(payload["brand_assets"]):
            if not isinstance(asset, dict):
                continue
            doc_id = asset.get("record_document_id")
            if isinstance(asset.get("file"), dict):
                doc_id = _upload_profile_file(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    folder_name="Company profile",
                    record_type="document",
                    title=str(asset.get("label") or asset.get("asset_kind") or "Brand Asset"),
                    file_obj=asset["file"],
                    metadata={"asset_kind": str(asset.get("asset_kind") or "logo")},
                    actor_id=actor_id,
                )
            prepared_brand_docs[idx] = doc_id

    prepared_website_checks: Dict[int, Dict[str, Any]] = {}
    if "websites" in present and isinstance(payload["websites"], list):
        for idx, site in enumerate(payload["websites"]):
            if not isinstance(site, dict) or not str(site.get("url") or "").strip():
                continue
            url = str(site.get("url") or "").strip()
            prepared_website_checks[idx] = (
                check_website_reachability(url)
                if site.get("check", True)
                else {"reachability_status": "UNCHECKED", "http_status": None, "last_checked_at": None, "error_detail": None}
            )

    with db.get_connection() as conn:
        ensure_profile_tables(conn)

        if "legal" in present and isinstance(payload["legal"], dict):
            raw_legal = payload["legal"]
            masked_taxes = []
            for tax in raw_legal.get("tax_ids") or []:
                if not isinstance(tax, dict):
                    continue
                raw_val = str(tax.get("value") or tax.get("number") or "").strip()
                secret_ref = tax.get("secret_ref")
                if raw_val:
                    secret_ref = _store_secret(conn, tenant_id, company_id, "tax_id", raw_val, actor_id)
                    masked = mask_sensitive(raw_val)
                else:
                    masked = str(tax.get("masked") or "")
                masked_taxes.append({
                    "label": str(tax.get("label") or "TAX_ID").strip()[:60],
                    "masked": masked,
                    "secret_ref": secret_ref,
                })
            clean_legal = {
                "legal_name": str(raw_legal.get("legal_name") or "").strip()[:200],
                "registration_number": str(raw_legal.get("registration_number") or "").strip()[:120],
                "tax_ids": masked_taxes,
                "incorporation_date": str(raw_legal.get("incorporation_date") or "").strip()[:32],
                "incorporation_country": str(raw_legal.get("incorporation_country") or "").strip()[:80],
            }
            conn.execute(
                """
                INSERT INTO company_profile_sections (company_id, tenant_id, legal_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (company_id) DO UPDATE SET legal_json = EXCLUDED.legal_json, updated_at = EXCLUDED.updated_at
                """,
                (company_id, tenant_id, json.dumps(clean_legal), now),
            )
            history_entries.append(("legal", "legal", json.dumps(before.get("legal") or {}), json.dumps(clean_legal)))

        if "licences" in present and isinstance(payload["licences"], list):
            conn.execute("DELETE FROM company_licences WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            saved_lics = []
            for idx, lic in enumerate(payload["licences"]):
                if not isinstance(lic, dict):
                    continue
                lid = str(lic.get("id") or f"lic_{uuid.uuid4().hex[:10]}")
                ltype = str(lic.get("licence_type") or lic.get("type") or "Licence").strip()[:120]
                number = str(lic.get("number") or "").strip()[:120]
                issuer = str(lic.get("issuer") or "").strip()[:160]
                issue_date = str(lic.get("issue_date") or "").strip()[:32]
                expiry_date = str(lic.get("expiry_date") or "").strip()[:32]
                doc_id = prepared_licence_docs.get(idx, lic.get("record_document_id"))
                _, reminders = _compute_reminders(expiry_date)
                conn.execute(
                    """
                    INSERT INTO company_licences (
                        id, tenant_id, company_id, licence_type, number, issuer, issue_date,
                        expiry_date, record_document_id, status, reminders_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        lid, tenant_id, company_id, ltype, number, issuer, issue_date,
                        expiry_date, doc_id, str(lic.get("status") or "ACTIVE"),
                        json.dumps(reminders), now, now,
                    ),
                )
                saved_lics.append({"licence_type": ltype, "number": number, "expiry_date": expiry_date})
            history_entries.append(("licences", "licences", json.dumps(len(before.get("licences") or [])), json.dumps(saved_lics)))

        if "locations" in present and isinstance(payload["locations"], list):
            conn.execute("DELETE FROM company_locations WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            for loc in payload["locations"]:
                if not isinstance(loc, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO company_locations (
                        id, tenant_id, company_id, label, address, location_type, contact, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(loc.get("id") or f"loc_{uuid.uuid4().hex[:10]}"),
                        tenant_id,
                        company_id,
                        str(loc.get("label") or "").strip()[:120],
                        str(loc.get("address") or "").strip()[:500],
                        str(loc.get("location_type") or "BRANCH").strip()[:60],
                        str(loc.get("contact") or "").strip()[:160],
                        now,
                        now,
                    ),
                )
            history_entries.append(("locations", "locations", str(len(before.get("locations") or [])), str(len(payload["locations"]))))

        if "websites" in present and isinstance(payload["websites"], list):
            conn.execute("DELETE FROM company_websites WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            for idx, site in enumerate(payload["websites"]):
                if not isinstance(site, dict):
                    continue
                url = str(site.get("url") or "").strip()
                if not url:
                    continue
                purpose = str(site.get("purpose") or "main_site").strip().lower()
                if purpose not in ALLOWED_WEBSITE_PURPOSES:
                    purpose = "other"
                check = prepared_website_checks[idx]
                conn.execute(
                    """
                    INSERT INTO company_websites (
                        id, tenant_id, company_id, url, purpose, reachability_status,
                        http_status, last_checked_at, error_detail, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(site.get("id") or f"web_{uuid.uuid4().hex[:10]}"),
                        tenant_id,
                        company_id,
                        url[:2048],
                        purpose,
                        check["reachability_status"],
                        check["http_status"],
                        check["last_checked_at"],
                        check["error_detail"],
                        now,
                        now,
                    ),
                )
            history_entries.append(("websites", "websites", str(len(before.get("websites") or [])), str(len(payload["websites"]))))

        if "social_accounts" in present and isinstance(payload["social_accounts"], list):
            existing_refs = {a["id"]: a.get("secret_ref") for a in (before.get("social_accounts") or [])}
            conn.execute("DELETE FROM company_social_accounts WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            for acct in payload["social_accounts"]:
                if not isinstance(acct, dict):
                    continue
                aid = str(acct.get("id") or f"soc_{uuid.uuid4().hex[:10]}")
                mode = str(acct.get("access_mode") or "read_only").strip().lower()
                raw_cred = str(acct.get("credential_token") or acct.get("password") or acct.get("token") or "").strip()
                secret_ref = acct.get("secret_ref") or existing_refs.get(aid)
                if raw_cred:
                    secret_ref = _store_secret(conn, tenant_id, company_id, f"social_{acct.get('platform', 'other')}", raw_cred, actor_id)
                conn.execute(
                    """
                    INSERT INTO company_social_accounts (
                        id, tenant_id, company_id, platform, handle, url, access_mode, secret_ref, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        aid,
                        tenant_id,
                        company_id,
                        str(acct.get("platform") or "other").strip().lower()[:60],
                        str(acct.get("handle") or "").strip()[:120],
                        str(acct.get("url") or "").strip()[:2048],
                        mode,
                        secret_ref,
                        now,
                        now,
                    ),
                )
            history_entries.append(("social_accounts", "social_accounts", str(len(before.get("social_accounts") or [])), str(len(payload["social_accounts"]))))

        if "brand_assets" in present and isinstance(payload["brand_assets"], list):
            conn.execute("DELETE FROM company_brand_assets WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            for idx, asset in enumerate(payload["brand_assets"]):
                if not isinstance(asset, dict):
                    continue
                doc_id = prepared_brand_docs.get(idx, asset.get("record_document_id"))
                conn.execute(
                    """
                    INSERT INTO company_brand_assets (
                        id, tenant_id, company_id, asset_kind, label, value_text, record_document_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(asset.get("id") or f"brd_{uuid.uuid4().hex[:10]}"),
                        tenant_id,
                        company_id,
                        str(asset.get("asset_kind") or "logo").strip()[:60],
                        str(asset.get("label") or "").strip()[:120],
                        str(asset.get("value_text") or "").strip()[:500],
                        doc_id,
                        now,
                        now,
                    ),
                )
            history_entries.append(("brand_assets", "brand_assets", str(len(before.get("brand_assets") or [])), str(len(payload["brand_assets"]))))

        if "tools" in present and isinstance(payload["tools"], list):
            existing_t_refs = {t["id"]: t.get("secret_ref") for t in (before.get("tools") or [])}
            conn.execute("DELETE FROM company_tools WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
            for tool in payload["tools"]:
                if not isinstance(tool, dict):
                    continue
                tid = str(tool.get("id") or f"tool_{uuid.uuid4().hex[:10]}")
                raw_cred = str(tool.get("credential_token") or tool.get("api_key") or "").strip()
                secret_ref = tool.get("secret_ref") or existing_t_refs.get(tid)
                if raw_cred:
                    secret_ref = _store_secret(conn, tenant_id, company_id, f"tool_{tool.get('name', 'sys')}", raw_cred, actor_id)
                conn.execute(
                    """
                    INSERT INTO company_tools (
                        id, tenant_id, company_id, name, purpose, owner, link, secret_ref, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        tenant_id,
                        company_id,
                        str(tool.get("name") or "").strip()[:120],
                        str(tool.get("purpose") or "").strip()[:300],
                        str(tool.get("owner") or "").strip()[:120],
                        str(tool.get("link") or "").strip()[:2048],
                        secret_ref,
                        now,
                        now,
                    ),
                )
            history_entries.append(("tools", "tools", str(len(before.get("tools") or [])), str(len(payload["tools"]))))

        for sec, field_name, old_val, new_val in history_entries:
            conn.execute(
                """
                INSERT INTO company_profile_history (
                    id, tenant_id, company_id, section, actor_id, field_name, old_value, new_value, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"cph_{uuid.uuid4().hex[:12]}", tenant_id, company_id, sec, actor_id, field_name, old_val, new_val, now),
            )
        conn.commit()

    return present


def record_profile_history_fields(
    *,
    tenant_id: str,
    company_id: str,
    actor_id: str,
    changes: List[Tuple[str, Any, Any]],
) -> None:
    if not changes:
        return
    now = time.time()
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        for field_name, old_v, new_v in changes:
            conn.execute(
                """
                INSERT INTO company_profile_history (
                    id, tenant_id, company_id, section, actor_id, field_name, old_value, new_value, created_at
                ) VALUES (?, ?, ?, 'core', ?, ?, ?, ?, ?)
                """,
                (
                    f"cph_{uuid.uuid4().hex[:12]}",
                    tenant_id,
                    company_id,
                    actor_id,
                    field_name,
                    "" if old_v is None else str(old_v),
                    "" if new_v is None else str(new_v),
                    now,
                ),
            )
        conn.commit()


def emit_ceo_replan_event(
    *,
    tenant_id: str,
    company_id: str,
    changed_fields: List[str],
    actor_id: str,
) -> Optional[Dict[str, Any]]:
    if not changed_fields:
        return None
    ev_id = f"ceoev_{uuid.uuid4().hex[:12]}"
    now = time.time()
    summary = f"Company details updated ({', '.join(changed_fields)}) by {actor_id}; AI CEO re-plan queued."
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        conn.execute(
            """
            INSERT INTO company_ceo_events (
                id, tenant_id, company_id, event_type, summary, changed_fields_json, status, created_at
            ) VALUES (?, ?, ?, 'COMPANY_PROFILE_UPDATED', ?, ?, 'PENDING_REPLAN', ?)
            """,
            (ev_id, tenant_id, company_id, summary, json.dumps(changed_fields), now),
        )
        conn.commit()
    try:
        from core.memory import MemoryTier, OrganizationalMemory, OrganizationalMemoryType
        OrganizationalMemory.store_memory(
            tenant_id=tenant_id,
            company_id=company_id,
            memory_tier=MemoryTier.COMPANY,
            memory_type=OrganizationalMemoryType.DECISION,
            content=summary,
        )
    except Exception:
        pass
    return {"id": ev_id, "summary": summary, "changed_fields": changed_fields, "status": "PENDING_REPLAN", "created_at": now}


def expiring_licences(tenant_id: str, company_id: str, within_days: int = 30) -> List[Dict[str, Any]]:
    today = datetime.date.today()
    cutoff = (today + datetime.timedelta(days=int(within_days))).isoformat()
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        rows = conn.execute(
            """
            SELECT * FROM company_licences
            WHERE tenant_id = ? AND company_id = ? AND expiry_date <> '' AND expiry_date <= ?
            ORDER BY expiry_date ASC
            """,
            (tenant_id, company_id, cutoff),
        ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        try:
            exp = datetime.date.fromisoformat(str(item["expiry_date"])[:10])
            item["days_remaining"] = (exp - today).days
        except ValueError:
            item["days_remaining"] = None
        out.append(item)
    return out


def list_profile_history(tenant_id: str, company_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        rows = conn.execute(
            "SELECT * FROM company_profile_history WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, company_id, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def list_ceo_events(tenant_id: str, company_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    with db.get_connection() as conn:
        ensure_profile_tables(conn)
        rows = conn.execute(
            "SELECT * FROM company_ceo_events WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, company_id, int(limit)),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["changed_fields"] = json.loads(item.get("changed_fields_json") or "[]")
        except Exception:
            item["changed_fields"] = []
        out.append(item)
    return out
