"""ZONATA Step 6 — Independent Empirical Verification Checks.

Every check verifies external ground truth directly (HTTP read-back via pinned_http_request,
SHA-256 file checksum, tenant-scoped DB record read-back, email delivery status, and deploy
health/version check). Never trusts an agent self-report.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.net_safety import SSRFError, pinned_http_request

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SENSITIVE_PATH_RE = re.compile(r"(\.env|\.pem|\.key|id_rsa|id_ed25519|/etc/shadow|/etc/passwd)", re.I)
ALLOWED_READBACK_TABLES = frozenset({
    "email_drafts",
    "action_approvals",
    "durable_missions",
    "durable_mission_steps",
    "coworker_playbooks",
})


def _effective_allow_loopback(requested: bool) -> bool:
    if not requested:
        return False
    from core.runtime_env import is_dev_environment
    return is_dev_environment()


@dataclass(frozen=True)
class IndependentCheckResult:
    check_name: str
    verified: bool
    status: str  # VERIFIED | FAILED | SSRF_BLOCKED | MISSING
    details: Dict[str, Any] = field(default_factory=dict)
    checked_at: float = field(default_factory=time.time)


def verify_http_site(
    base_url: str,
    required_pages: Optional[List[str]] = None,
    *,
    allow_loopback: bool = False,
    expected_substrings: Optional[Dict[str, str]] = None,
    timeout: float = 5.0,
) -> IndependentCheckResult:
    """Verifies a website is reachable over HTTP(S) and every required page returns 200."""
    pages = list(required_pages or ["/"])
    exp_map = dict(expected_substrings or {})
    results: Dict[str, Any] = {}
    all_ok = True
    base_parsed = urllib.parse.urlparse(base_url)
    eff_loopback = _effective_allow_loopback(allow_loopback)
    for page in pages:
        target = urllib.parse.urljoin(base_url.rstrip("/") + "/", page.lstrip("/")) if page != "/" else base_url
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme not in ("http", "https"):
            return IndependentCheckResult("verify_http_site", False, "FAILED", {"error": f"Blocked scheme: {parsed.scheme}", "url": target})
        if (parsed.scheme, parsed.netloc) != (base_parsed.scheme, base_parsed.netloc):
            return IndependentCheckResult("verify_http_site", False, "FAILED", {"error": "Cross-origin page path rejected", "url": target})
        try:
            code, _hdrs, raw = pinned_http_request(
                target,
                headers={"User-Agent": "ZONATA-IndependentVerifier/1.0"},
                timeout=timeout,
                max_bytes=524288,
                allow_loopback=eff_loopback,
            )
            body = raw.decode("utf-8", errors="replace")
            sub = exp_map.get(page)
            sub_ok = (sub is None) or (sub in body)
            page_ok = (200 <= code < 300) and sub_ok
            results[page] = {"status_code": code, "bytes": len(raw), "substring_match": sub_ok, "ok": page_ok}
            if not page_ok:
                all_ok = False
        except SSRFError as exc:
            return IndependentCheckResult("verify_http_site", False, "SSRF_BLOCKED", {"url": target, "error": str(exc)})
        except Exception as exc:
            results[page] = {"ok": False, "error": str(exc)}
            all_ok = False
    return IndependentCheckResult(
        "verify_http_site", all_ok, "VERIFIED" if all_ok else "FAILED",
        {"base_url": base_url, "pages": results},
    )


def verify_file_checksum(file_path: str, expected_sha256: str, *, allowed_root: Optional[str] = None) -> IndependentCheckResult:
    """Computes SHA-256 of a real non-symlink file within allowed_root (blocks secret paths)."""
    if not file_path or _SENSITIVE_PATH_RE.search(str(file_path)):
        return IndependentCheckResult("verify_file_checksum", False, "FAILED", {"error": "Blocked sensitive path"})
    if os.path.islink(file_path):
        return IndependentCheckResult("verify_file_checksum", False, "FAILED", {"error": "Symlinks rejected"})
    real_p = os.path.realpath(file_path)
    if allowed_root:
        root_r = os.path.realpath(allowed_root)
        if os.path.commonpath([real_p, root_r]) != root_r:
            return IndependentCheckResult("verify_file_checksum", False, "FAILED", {"error": "Path escapes allowed_root"})
    if not os.path.isfile(real_p):
        return IndependentCheckResult("verify_file_checksum", False, "MISSING", {"file_path": file_path})
    h = hashlib.sha256()
    size = 0
    with open(real_p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
            size += len(chunk)
    actual = h.hexdigest()
    ok = actual.lower() == str(expected_sha256 or "").strip().lower()
    return IndependentCheckResult(
        "verify_file_checksum", ok, "VERIFIED" if ok else "FAILED",
        {"file_path": file_path, "size_bytes": size, "matched": ok},
    )


def verify_db_record(
    table: str,
    key_col: str,
    key_val: Any,
    expected_fields: Dict[str, Any],
    *,
    tenant_id: str,
    company_id: str,
    allowed_tables: Optional[frozenset] = None,
) -> IndependentCheckResult:
    """Tenant+company-scoped allowlisted DB read-back verifying expected values without leaking raw mismatch values."""
    if not str(tenant_id or "").strip() or not str(company_id or "").strip():
        raise ValueError("tenant_id and company_id are mandatory for verify_db_record")
    allow = allowed_tables if allowed_tables is not None else ALLOWED_READBACK_TABLES
    if table not in allow:
        return IndependentCheckResult("verify_db_record", False, "FAILED", {"error": f"Table '{table}' is not in read-back allowlist"})
    for ident in (table, key_col, *expected_fields.keys()):
        if not _SAFE_IDENT_RE.match(str(ident)):
            return IndependentCheckResult("verify_db_record", False, "FAILED", {"error": f"Invalid SQL identifier: {ident}"})
    cols = list(expected_fields.keys())
    if not cols:
        return IndependentCheckResult("verify_db_record", False, "FAILED", {"error": "No expected_fields supplied"})
    from core.db import db
    where = f"{key_col} = ? AND tenant_id = ? AND company_id = ?"
    params: List[Any] = [key_val, tenant_id, company_id]
    with db.get_connection() as conn:
        row = conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE {where}", tuple(params)).fetchone()
    if not row:
        return IndependentCheckResult("verify_db_record", False, "MISSING", {"table": table, "key": str(key_val)})
    mismatched_cols = [col for i, col in enumerate(cols) if row[i] != expected_fields[col]]
    ok = len(mismatched_cols) == 0
    return IndependentCheckResult(
        "verify_db_record", ok, "VERIFIED" if ok else "FAILED",
        {"table": table, "key": str(key_val), "mismatched_columns": mismatched_cols},
    )


def verify_delivery_status(draft_id: str, *, tenant_id: str, company_id: str) -> IndependentCheckResult:
    """Verifies an email draft is durably SENT with a non-empty provider message_id."""
    if not tenant_id or not company_id:
        raise ValueError("tenant_id and company_id are mandatory")
    from core.db import db
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT status, message_id FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
            (draft_id, tenant_id, company_id),
        ).fetchone()
    if not row:
        return IndependentCheckResult("verify_delivery_status", False, "MISSING", {"draft_id": draft_id})
    status = str(row[0] or "").upper()
    msg_id = str(row[1] or "")
    ok = (status == "SENT") and bool(msg_id)
    return IndependentCheckResult(
        "verify_delivery_status", ok, "VERIFIED" if ok else "FAILED",
        {"draft_id": draft_id, "status": status, "message_id": msg_id},
    )


def verify_deployment_health(
    health_url: str,
    *,
    expected_version: Optional[str] = None,
    rollback_target: Optional[str] = None,
    allow_loopback: bool = False,
) -> IndependentCheckResult:
    """Verifies deployed service returns HTTP 200 and matches expected version when specified."""
    import json
    eff_loopback = _effective_allow_loopback(allow_loopback)
    try:
        code, _hdrs, raw = pinned_http_request(
            health_url,
            headers={"User-Agent": "ZONATA-DeployVerifier/1.0"},
            timeout=5.0,
            max_bytes=65536,
            allow_loopback=eff_loopback,
        )
    except SSRFError as exc:
        return IndependentCheckResult("verify_deployment_health", False, "SSRF_BLOCKED", {"url": health_url, "error": str(exc)})
    except Exception as exc:
        return IndependentCheckResult("verify_deployment_health", False, "FAILED", {"url": health_url, "error": str(exc), "rollback_target": rollback_target})
    version_ok = True
    actual_version = None
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        if isinstance(payload, dict):
            actual_version = payload.get("version")
            if expected_version is not None:
                version_ok = str(actual_version) == str(expected_version)
        elif expected_version is not None:
            version_ok = False
    except Exception:
        if expected_version is not None:
            version_ok = False
    ok = (code == 200) and version_ok
    return IndependentCheckResult(
        "verify_deployment_health", ok, "VERIFIED" if ok else "FAILED",
        {"url": health_url, "status_code": code, "actual_version": actual_version, "expected_version": expected_version, "rollback_target": rollback_target},
    )
