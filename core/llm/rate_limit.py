"""Per-API-key LLM Rate Limiter, Secret Redaction & Deferred Queue (Prompt 04 L1).

All free-tier limits belong to the API key, keyed by a keyed HMAC-SHA-256
fingerprint so raw secrets are never persisted in rate-limit tables, and strictly
isolated by ``tenant_id`` under PostgreSQL forced RLS.

Concurrency guarantee:
- SQLite: ``BEGIN IMMEDIATE`` serializes concurrent threads/processes before reading
  or updating ``llm_rate_limit_windows``.
- PostgreSQL: ``INSERT ... ON CONFLICT DO NOTHING`` followed by ``SELECT ... FOR UPDATE``
  locks the row inside the transaction before reading/incrementing counters.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.db import db, tenant_scope
from core.llm.openrouter_facts import OPENROUTER_FACTS
from core.settings.service import settings_v2_service

_SECRET_PATTERN = re.compile(
    r"(sk-(?:or-v1-|ant-|proj-)?[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{8,}|xai-[A-Za-z0-9_\-]{8,})"
)


def _api_key_hash_secret() -> bytes:
    for env_name in (
        "ZONATA_LLM_KEY_HASH_SECRET",
        "SECRET_VAULT_KEY",
        "ZONATA_AUTH_SECRET",
        "KMS_MASTER_KEY",
    ):
        value = (os.environ.get(env_name) or "").strip()
        if value:
            return value.encode("utf-8")
    try:
        from core.secrets import SecretManager
        managed = SecretManager.get_secret("sec_llm_api_key_hash")
        if managed:
            return str(managed).encode("utf-8")
    except Exception:
        pass
    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
    if app_env in ("production", "prod", "staging") or os.environ.get("ZONATA_STRICT_AUTH", "0") == "1":
        raise RuntimeError(
            "LLM API key fingerprint secret is required in production/staging "
            "(set ZONATA_LLM_KEY_HASH_SECRET or SECRET_VAULT_KEY)."
        )
    return b"zonata-llm-api-key-fingerprint-dev-v1"


def api_key_hash(api_key: str) -> str:
    """Return a non-reversible PBKDF2-HMAC-SHA-256 fingerprint for an API key."""
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(api_key or "").encode("utf-8"),
        b"zonata-llm-api-key-v1:" + _api_key_hash_secret(),
        120_000,
        dklen=32,
    ).hex()


def redact_secret_values(text: Any, *extra_secrets: Optional[str]) -> str:
    """Scrub exact secret literals and well-known token prefixes from text."""
    out = str(text or "")
    for sec in extra_secrets:
        s = str(sec or "").strip()
        if len(s) >= 6:
            out = out.replace(s, "[REDACTED_KEY]")
    out = _SECRET_PATTERN.sub("[REDACTED_KEY]", out)
    return out


_ENSURED_SCHEMA_TARGETS: set = set()


def _db_target_key() -> tuple:
    return (
        db.get_dialect() if hasattr(db, "get_dialect") else "sqlite",
        getattr(db, "db_path", None) or "",
        getattr(db, "database_url", None) or "",
    )


def _ensure_tables(conn: Any, force: bool = False) -> None:
    settings_v2_service._maybe_ensure_schema(conn)


def _begin_sqlite_write_lock(conn: Any) -> None:
    """Acquire SQLite RESERVED write lock before reading counters across threads/processes."""
    if db.is_postgresql():
        return
    deadline = time.monotonic() + 30.0
    while True:
        try:
            conn.execute("BEGIN IMMEDIATE")
            return
        except Exception as exc:
            msg = str(exc).lower()
            if "within a transaction" in msg:
                return
            if "locked" in msg or "busy" in msg:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.015)
                continue
            raise


def consume_rate_slot(
    api_key: str,
    provider: str = "openrouter_free",
    rpm_limit: int = OPENROUTER_FACTS["free_rpm_limit"],
    daily_limit: int = OPENROUTER_FACTS["free_daily_limit_under_10_credits"],
    *,
    tenant_id: str = "tnt_primary",
    company_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Atomically consume 1 slot from the per-API-key RPM & UTC-day counters.

    Returns ``{"allowed": True, ...}`` or ``{"allowed": False, "reason": ...}``.
    """
    if not api_key:
        return {"allowed": True, "skipped": True}
    tid = str(tenant_id or "tnt_primary")
    khash = api_key_hash(api_key)
    now = time.time()
    day_key = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")
    rpm_lim = max(1, int(rpm_limit or OPENROUTER_FACTS["free_rpm_limit"]))
    day_lim = max(1, int(daily_limit or OPENROUTER_FACTS["free_daily_limit_under_10_credits"]))

    with tenant_scope(tid, company_id):
        with db.get_connection() as conn:
            _ensure_tables(conn)
            if db.is_postgresql():
                conn.execute(
                    "INSERT INTO llm_rate_limit_windows "
                    "(tenant_id, api_key_hash, provider, rpm_window_start, rpm_count, rpm_limit, "
                    "day_key, daily_count, daily_limit, updated_at) "
                    "VALUES (?, ?, ?, ?, 0, ?, ?, 0, ?, ?) "
                    "ON CONFLICT (tenant_id, api_key_hash) DO NOTHING",
                    (tid, khash, provider, now, rpm_lim, day_key, day_lim, now),
                )
                row = conn.execute(
                    "SELECT rpm_window_start, rpm_count, day_key, daily_count "
                    "FROM llm_rate_limit_windows WHERE tenant_id = ? AND api_key_hash = ? FOR UPDATE",
                    (tid, khash),
                ).fetchone()
            else:
                _begin_sqlite_write_lock(conn)
                try:
                    row = conn.execute(
                        "SELECT rpm_window_start, rpm_count, day_key, daily_count "
                        "FROM llm_rate_limit_windows WHERE tenant_id = ? AND api_key_hash = ?",
                        (tid, khash),
                    ).fetchone()
                except Exception as exc:
                    if "no such table" in str(exc).lower():
                        try:
                            conn.rollback()
                        except Exception:
                            pass
                        _ensure_tables(conn, force=True)
                        _begin_sqlite_write_lock(conn)
                        row = conn.execute(
                            "SELECT rpm_window_start, rpm_count, day_key, daily_count "
                            "FROM llm_rate_limit_windows WHERE tenant_id = ? AND api_key_hash = ?",
                            (tid, khash),
                        ).fetchone()
                    else:
                        raise
                if not row:
                    conn.execute(
                        "INSERT INTO llm_rate_limit_windows "
                        "(tenant_id, api_key_hash, provider, rpm_window_start, rpm_count, rpm_limit, "
                        "day_key, daily_count, daily_limit, updated_at) "
                        "VALUES (?, ?, ?, ?, 1, ?, ?, 1, ?, ?)",
                        (tid, khash, provider, now, rpm_lim, day_key, day_lim, now),
                    )
                    conn.commit()
                    return {
                        "allowed": True,
                        "rpm_used": 1,
                        "rpm_limit": rpm_lim,
                        "daily_used": 1,
                        "daily_limit": day_lim,
                    }

            win_start = float(row[0] or 0.0)
            rpm_cnt = int(row[1] or 0)
            stored_day = str(row[2] or "")
            day_cnt = int(row[3] or 0)

            if (now - win_start) >= 60.0:
                win_start = now
                rpm_cnt = 0
            if stored_day != day_key:
                stored_day = day_key
                day_cnt = 0

            if rpm_cnt >= rpm_lim:
                try:
                    conn.rollback()
                except Exception:
                    pass
                retry_after = max(1, int(60.0 - max(0.0, now - win_start)) + 1)
                return {
                    "allowed": False,
                    "reason": "RPM_LIMIT_REACHED",
                    "retry_after_seconds": retry_after,
                    "rpm_used": rpm_cnt,
                    "rpm_limit": rpm_lim,
                    "daily_used": day_cnt,
                    "daily_limit": day_lim,
                }

            if day_cnt >= day_lim:
                try:
                    conn.rollback()
                except Exception:
                    pass
                return {
                    "allowed": False,
                    "reason": "DAILY_LIMIT_REACHED",
                    "retry_after_seconds": 300,
                    "rpm_used": rpm_cnt,
                    "rpm_limit": rpm_lim,
                    "daily_used": day_cnt,
                    "daily_limit": day_lim,
                }

            conn.execute(
                "UPDATE llm_rate_limit_windows SET provider = ?, rpm_window_start = ?, rpm_count = ?, rpm_limit = ?, "
                "day_key = ?, daily_count = ?, daily_limit = ?, updated_at = ? WHERE tenant_id = ? AND api_key_hash = ?",
                (provider, win_start, rpm_cnt + 1, rpm_lim, stored_day, day_cnt + 1, day_lim, now, tid, khash),
            )
            conn.commit()
            return {
                "allowed": True,
                "rpm_used": rpm_cnt + 1,
                "rpm_limit": rpm_lim,
                "daily_used": day_cnt + 1,
                "daily_limit": day_lim,
            }


def enqueue_deferred_chat(
    *,
    tenant_id: str,
    company_id: str,
    department_id: Optional[str],
    agent_id: Optional[str],
    user_id: Optional[str],
    task_class: str,
    provider: str,
    model: str,
    payload: Dict[str, Any],
    delay_seconds: float = 60.0,
    reason: str = "RATE_LIMIT_DEFERRED",
) -> Dict[str, Any]:
    """Persist background LLM work for later execution via /internal/tick."""
    now = time.time()
    qid = f"llmq_{uuid.uuid4().hex[:14]}"
    not_before = now + max(1.0, float(delay_seconds or 60.0))
    tid = str(tenant_id or "tnt_primary")
    cid = str(company_id or "comp_primary")
    with tenant_scope(tid, cid):
        with db.get_connection() as conn:
            _ensure_tables(conn)
            conn.execute(
                "INSERT INTO llm_deferred_queue "
                "(id, tenant_id, company_id, department_id, agent_id, user_id, task_class, provider, model, "
                "payload_json, status, attempts, max_attempts, not_before, last_error, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', 0, 5, ?, ?, ?, ?)",
                (
                    qid, tid, cid, department_id, agent_id, user_id,
                    task_class, provider, model, json.dumps(payload), not_before, reason, now, now,
                ),
            )
            conn.commit()
    return {"queue_id": qid, "status": "QUEUED", "queued": True, "not_before": not_before, "reason": reason}


def list_queue_items(tenant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    tid = str(tenant_id or "tnt_primary")
    with tenant_scope(tid):
        with db.get_connection() as conn:
            _ensure_tables(conn)
            rows = conn.execute(
                "SELECT id, tenant_id, company_id, task_class, provider, model, status, attempts, "
                "not_before, last_error, result_json, created_at, updated_at "
                "FROM llm_deferred_queue WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                (tid, max(1, min(int(limit or 100), 500))),
            ).fetchall()
    out = []
    for r in rows:
        res_obj = {}
        try:
            res_obj = json.loads(r[10] or "{}")
        except Exception:
            res_obj = {}
        out.append({
            "id": r[0], "tenant_id": r[1], "company_id": r[2], "task_class": r[3],
            "provider": r[4], "model": r[5], "status": r[6], "attempts": int(r[7] or 0),
            "not_before": float(r[8] or 0), "last_error": r[9] or "", "result": res_obj,
            "created_at": float(r[11] or 0), "updated_at": float(r[12] or 0),
        })
    return out


def _candidate_tenants(conn: Any, explicit_tenant_id: Optional[str]) -> List[str]:
    if explicit_tenant_id and explicit_tenant_id not in ("", "default"):
        return [explicit_tenant_id]
    tids: List[str] = []
    try:
        rows = conn.execute("SELECT tenant_id FROM tenants").fetchall()
        for r in rows:
            if r and r[0] and str(r[0]) not in tids:
                tids.append(str(r[0]))
    except Exception:
        pass
    try:
        rows = conn.execute(
            "SELECT DISTINCT tenant_id FROM llm_deferred_queue WHERE status = 'QUEUED'"
        ).fetchall()
        for r in rows:
            if r and r[0] and str(r[0]) not in tids:
                tids.append(str(r[0]))
    except Exception:
        pass
    for fallback in ("tnt_primary", "default"):
        if fallback not in tids:
            tids.append(fallback)
    return tids


def drain_deferred_queue(
    max_items: int = 25,
    *,
    tenant_id: Optional[str] = None,
    company_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute ready queued LLM items during /internal/tick inside tenant_scope."""
    now = time.time()
    drained = 0
    requeued = 0
    failed = 0
    remaining = max(1, min(int(max_items or 25), 100))

    with db.get_connection() as boot_conn:
        _ensure_tables(boot_conn)
        candidate_tids = _candidate_tenants(boot_conn, tenant_id)

    from core.llm_runtime import llm_runtime

    for cur_tid in candidate_tids:
        if remaining <= 0:
            break
        with tenant_scope(cur_tid, company_id):
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT id, tenant_id, company_id, department_id, agent_id, user_id, task_class, "
                    "payload_json, attempts, max_attempts "
                    "FROM llm_deferred_queue WHERE tenant_id = ? AND status = 'QUEUED' AND not_before <= ? "
                    "ORDER BY created_at ASC LIMIT ?",
                    (cur_tid, now, remaining),
                ).fetchall()

            for row in rows:
                qid, tid, cid, dept, agt, uid, tcls, payload_raw, attempts, max_att = row
                try:
                    payload = json.loads(payload_raw or "{}")
                except Exception:
                    payload = {}
                with tenant_scope(tid, cid):
                    res = llm_runtime.chat(
                        tenant_id=tid,
                        company_id=cid,
                        messages=payload.get("messages") or [],
                        system=payload.get("system"),
                        max_tokens=payload.get("max_tokens"),
                        temperature=float(payload.get("temperature", 0.3)),
                        intent=str(payload.get("intent") or "deferred_tick"),
                        task_class=tcls,
                        department_id=dept,
                        agent_id=agt,
                        user_id=uid,
                        model_override=payload.get("model_override"),
                        allow_queue=False,
                        queue_id=qid,
                    )
                    now2 = time.time()
                    with db.get_connection() as conn:
                        if res.ok and not res.degraded:
                            conn.execute(
                                "UPDATE llm_deferred_queue SET status = 'COMPLETED', attempts = ?, result_json = ?, updated_at = ? "
                                "WHERE id = ? AND tenant_id = ?",
                                (int(attempts or 0) + 1, json.dumps(res.as_dict()), now2, qid, tid),
                            )
                            if str(payload.get("intent") or "") == "org_tailoring":
                                try:
                                    from core.org_builder.builder import OrgBuilderService, _extract_json_object, validate_tailored_output
                                    parsed = _extract_json_object(res.content)
                                    ok_val, validated, rej = validate_tailored_output(tid, cid, parsed)
                                    if ok_val:
                                        conn.execute(
                                            "UPDATE company_org_blueprints SET build_mode = 'AI_CEO', build_status = 'DONE', "
                                            "tailored = 1, claimed_ai_designed = 1, proposed_departments_json = ?, "
                                            "model_used = ?, disclosure = ?, updated_at = ? "
                                            "WHERE tenant_id = ? AND company_id = ?",
                                            (
                                                json.dumps(validated.get("proposed_departments") or []),
                                                str(res.model or ""),
                                                f"Tailored asynchronously by AI CEO using '{res.model or ''}'.",
                                                now2,
                                                tid,
                                                cid,
                                            ),
                                        )
                                    else:
                                        conn.execute(
                                            "UPDATE company_org_blueprints SET build_status = 'MODEL_ERROR', tailor_error = ?, updated_at = ? "
                                            "WHERE tenant_id = ? AND company_id = ?",
                                            (rej, now2, tid, cid),
                                        )
                                except Exception:
                                    pass
                            drained += 1
                        elif int(attempts or 0) + 1 < int(max_att or 5) and res.code in ("RATE_LIMITED", "FREE_QUOTA_EXHAUSTED"):
                            conn.execute(
                                "UPDATE llm_deferred_queue SET attempts = ?, not_before = ?, last_error = ?, updated_at = ? "
                                "WHERE id = ? AND tenant_id = ?",
                                (int(attempts or 0) + 1, now2 + 60.0, str(res.error or res.code or ""), now2, qid, tid),
                            )
                            if str(payload.get("intent") or "") == "org_tailoring":
                                conn.execute(
                                    "UPDATE company_org_blueprints SET build_status = 'WAITING_QUOTA', tailor_error = ?, updated_at = ? "
                                    "WHERE tenant_id = ? AND company_id = ?",
                                    (str(res.code or "WAITING_QUOTA"), now2, tid, cid),
                                )
                            requeued += 1
                        else:
                            conn.execute(
                                "UPDATE llm_deferred_queue SET status = 'FAILED', attempts = ?, last_error = ?, updated_at = ? "
                                "WHERE id = ? AND tenant_id = ?",
                                (int(attempts or 0) + 1, str(res.error or "DEFERRED_FAILED"), now2, qid, tid),
                            )
                            if str(payload.get("intent") or "") == "org_tailoring":
                                conn.execute(
                                    "UPDATE company_org_blueprints SET build_status = 'MODEL_ERROR', tailor_error = ?, updated_at = ? "
                                    "WHERE tenant_id = ? AND company_id = ?",
                                    (str(res.code or "MODEL_ERROR"), now2, tid, cid),
                                )
                            failed += 1
                        conn.commit()
                remaining -= 1
                if remaining <= 0:
                    break

    return {"drained": drained, "requeued": requeued, "failed": failed}
