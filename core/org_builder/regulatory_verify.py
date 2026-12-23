"""Blocker 4 — Regulatory Source Truth Verification (SSRF-safe, fail-closed).

Rules:
  - A regulatory item is ``VERIFIED`` ONLY when a real HTTP fetch through
    ``core.net_safety.pinned_http_request`` returns HTTP 200, a non-error,
    non-blank page, AND the URL is claim-specific (not a bare authority homepage).
  - Anything else is ``UNVERIFIED_SOURCE`` (or ``UNREACHABLE`` if network/DNS/TLS
    failed). ``checked_on`` is set ONLY when an actual fetch occurred.
  - Items remain ``INFORM_ONLY`` / ``PREPARE_FOR_OWNER`` and never auto-file.
"""

from __future__ import annotations

import datetime
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from core.db import db
from core.net_safety import pinned_http_request
from core.org_builder.schema import ensure_org_builder_schema

UNVERIFIED_NOTE = "source not yet verified, confirm with a qualified adviser"

_ERROR_TITLE_MARKERS = (
    "request rejected",
    "page moved",
    "access denied",
    "just a moment",
    "forbidden",
    "not found",
    "404",
    "403",
    "503",
    "service unavailable",
    "error",
    "temporarily unavailable",
    "attention required",
    "captcha",
)


def is_claim_specific_url(url: Optional[str]) -> bool:
    """Return False for empty, non-http(s), or bare authority homepages (path '/' or '')."""
    if not url:
        return False
    try:
        parsed = urllib.parse.urlparse(str(url).strip())
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False
    path = (parsed.path or "").strip()
    query = (parsed.query or "").strip()
    if query:
        return True
    if not path or path == "/":
        return False
    # Reject trivial index-only roots like /index.html or /en/
    cleaned = path.strip("/").lower()
    if cleaned in ("", "index.html", "index.htm", "index.php", "home", "en"):
        return False
    return True


def _extract_title(html_text: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html_text or "", re.I | re.S)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip()


def classify_regulatory_fetch(url: Optional[str], status_code: Optional[int], body_text: str) -> str:
    """Pure fail-closed classifier for a real regulatory fetch outcome."""
    if not url or not is_claim_specific_url(url):
        return "UNVERIFIED_SOURCE"
    if status_code is None:
        return "UNREACHABLE"
    if int(status_code) != 200:
        return "UNVERIFIED_SOURCE"
    raw = (body_text or "").strip()
    if len(raw) < 120:
        return "UNVERIFIED_SOURCE"
    title = _extract_title(raw).lower()
    if "<html" in raw.lower() and not title:
        return "UNVERIFIED_SOURCE"
    if any(marker in title for marker in _ERROR_TITLE_MARKERS):
        return "UNVERIFIED_SOURCE"
    return "VERIFIED"


def verify_regulatory_url(url: Optional[str], *, timeout: float = 8.0) -> Dict[str, Any]:
    """Fetch a claim-specific URL via the shared SSRF-safe client and classify honestly."""
    now = time.time()
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if not url or not is_claim_specific_url(url):
        return {
            "source_url": None,
            "verification_status": "UNVERIFIED_SOURCE",
            "last_fetch_status": None,
            "last_fetched_at": None,
            "checked_on": None,
            "source_note": UNVERIFIED_NOTE,
        }
    try:
        status, hdrs, raw = pinned_http_request(url, timeout=timeout, max_bytes=2 * 1024 * 1024)
        body = raw.decode("utf-8", errors="ignore")
        vstat = classify_regulatory_fetch(url, status, body)
        return {
            "source_url": url if vstat == "VERIFIED" else url,
            "verification_status": vstat,
            "last_fetch_status": int(status),
            "last_fetched_at": now,
            "checked_on": today,
            "source_note": "" if vstat == "VERIFIED" else UNVERIFIED_NOTE,
        }
    except Exception as exc:
        return {
            "source_url": url,
            "verification_status": "UNREACHABLE",
            "last_fetch_status": None,
            "last_fetched_at": now,
            "checked_on": today,
            "source_note": f"{UNVERIFIED_NOTE} ({type(exc).__name__})",
        }


def run_weekly_regulatory_verification(
    tenant_id: Optional[str] = None,
    company_id: Optional[str] = None,
    *,
    max_items: int = 20,
    min_age_seconds: float = 7 * 86400.0,
) -> Dict[str, Any]:
    """Weekly tick job: re-verify stale active regulatory sources via SSRF-safe fetcher."""
    ensure_org_builder_schema()
    now = time.time()
    cutoff = now - float(min_age_seconds)
    sql = (
        "SELECT item_id, tenant_id, company_id, source_url FROM company_regulatory_items "
        "WHERE is_active = 1 AND source_url IS NOT NULL AND source_url != '' "
        "AND (last_fetched_at IS NULL OR last_fetched_at <= ?)"
    )
    params: List[Any] = [cutoff]
    if tenant_id and tenant_id not in ("", "default"):
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    if company_id:
        sql += " AND company_id = ?"
        params.append(company_id)
    sql += " LIMIT ?"
    params.append(max(1, min(int(max_items), 50)))

    verified = 0
    unverified = 0
    unreachable = 0
    with db.get_connection() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    for r in rows:
        item_id, tid, cid, url = r[0], r[1], r[2], r[3]
        outcome = verify_regulatory_url(url)
        if outcome["verification_status"] == "VERIFIED":
            verified += 1
        elif outcome["verification_status"] == "UNREACHABLE":
            unreachable += 1
        else:
            unverified += 1
        with db.get_connection() as conn:
            conn.execute(
                """
                UPDATE company_regulatory_items
                SET verification_status = ?, last_fetch_status = ?, last_fetched_at = ?,
                    checked_on = ?, source_note = ?, updated_at = ?
                WHERE item_id = ? AND tenant_id = ? AND company_id = ?
                """,
                (
                    outcome["verification_status"],
                    outcome["last_fetch_status"],
                    outcome["last_fetched_at"],
                    outcome["checked_on"],
                    outcome["source_note"],
                    now,
                    item_id,
                    tid,
                    cid,
                ),
            )
            conn.commit()
    return {"checked": len(rows), "verified": verified, "unverified": unverified, "unreachable": unreachable}
