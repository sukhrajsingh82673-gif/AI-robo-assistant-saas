"""Per-API-key LLM Rate Limiter, Secret Redaction & Deferred Queue (Prompt 04 L1).

All free-tier limits belong to the API key (never the tenant), keyed by
SHA-256 hash so raw secrets are never persisted in rate-limit tables.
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

from core.db import db
from core.llm.openrouter_facts import OPENROUTER_FACTS
from core.settings.service import settings_v2_service

_SECRET_PATTERN = re.compile(
    r"(sk-(?:or-v1-|ant-|proj-)?[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{8,}|xai-[A-Za-z0-9_\-]{8,})"
)


def api_key_hash(api_key: str) -> str:
    """Return a non-reversible SHA-256 fingerprint for an API key."""
    return hashlib.sha256(str(api_key or "").encode("utf-8")).hexdigest()


def redact_secret_values(text: Any, *extra_secrets: Optional[str]) -> str:
    """Scrub exact secret literals and well-known token prefixes from text."""
    out = str(text or "")
    for sec in extra_secrets:
        s = str(sec or "").strip()
        if len(s) >= 6:
            out = out.replace(s, "[REDACTED_KEY]")
    out = _SECRET_PATTERN.sub("[REDACTED_KEY]", out)
    return out


def _ensure_tables(conn: Any) -> None:
    try:
        settings_v2_service.ensure_schema(conn)
    except Exception:
        pass


def consume_rate_slot(
    api_key: str,
    provider: str,
    rpm_limit: int = OPENROUTER_FACTS["free_rpm_limit"],
    daily_limit: int = OPENROUTER_FACTS["free_daily_limit_under_10_credits"],
) -> Dict[str, Any]:
    """Consume 1 slot from the per-API-key RPM & UTC-day counters.

    Returns ``{"allowed": True, ...}`` or ``{"allowed": False, "reason": ...}``.
    """
    if not api_key:
        return {"allowed": True, "skipped": True}
    khash = api_key_hash(api_key)
    now = time.time()
    day_key = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")
    rpm_lim = max(1, int(rpm_limit or OPENROUTER_FACTS["free_rpm_limit"]))
    day_lim = max(1, int(daily_limit or OPENROUTER_FACTS["free_daily_limit_under_10_credits"]))

    with db.get_connection() as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT rpm_window_start, rpm_count, day_key, daily_count "
            "FROM llm_rate_limit_windows WHERE api_key_hash = ?",
            (khash,),
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO llm_rate_limit_windows "
                "(api_key_hash, provider, rpm_window_start, rpm_count, rpm_limit, day_key, daily_count, daily_limit, updated_at) "
                "VALUES (?, ?, ?, 1, ?, ?, 1, ?, ?)",
                (khash, provider, now, rpm_lim, day_key, day_lim, now),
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
            "day_key = ?, daily_count = ?, daily_limit = ?, updated_at = ? WHERE api_key_hash = ?",
            (provider, win_start, rpm_cnt + 1, rpm_lim, stored_day, day_cnt + 1, day_lim, now, khash),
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
    with db.get_connection() as conn:
        _ensure_tables(conn)
        conn.execute(
            "INSERT INTO llm_deferred_queue "
            "(id, tenant_id, company_id, department_id, agent_id, user_id, task_class, provider, model, "
            "payload_json, status, attempts, max_attempts, not_before, last_error, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', 0, 5, ?, ?, ?, ?)",
            (
                qid, tenant_id, company_id or "comp_primary", department_id, agent_id, user_id,
                task_class, provider, model, json.dumps(payload), not_before, reason, now, now,
            ),
        )
        conn.commit()
    return {"queue_id": qid, "status": "QUEUED", "queued": True, "not_before": not_before, "reason": reason}


def list_queue_items(tenant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    with db.get_connection() as conn:
        _ensure_tables(conn)
        rows = conn.execute(
            "SELECT id, tenant_id, company_id, task_class, provider, model, status, attempts, "
            "not_before, last_error, result_json, created_at, updated_at "
            "FROM llm_deferred_queue WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, max(1, min(int(limit or 100), 500))),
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


def drain_deferred_queue(max_items: int = 25) -> Dict[str, Any]:
    """Execute ready queued LLM items during /internal/tick."""
    now = time.time()
    drained = 0
    requeued = 0
    failed = 0
    with db.get_connection() as conn:
        _ensure_tables(conn)
        rows = conn.execute(
            "SELECT id, tenant_id, company_id, department_id, agent_id, user_id, task_class, "
            "payload_json, attempts, max_attempts "
            "FROM llm_deferred_queue WHERE status = 'QUEUED' AND not_before <= ? "
            "ORDER BY created_at ASC LIMIT ?",
            (now, max(1, min(int(max_items or 25), 100))),
        ).fetchall()

    from core.llm_runtime import llm_runtime

    for row in rows:
        qid, tid, cid, dept, agt, uid, tcls, payload_raw, attempts, max_att = row
        try:
            payload = json.loads(payload_raw or "{}")
        except Exception:
            payload = {}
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
                    "UPDATE llm_deferred_queue SET status = 'COMPLETED', attempts = ?, result_json = ?, updated_at = ? WHERE id = ?",
                    (int(attempts or 0) + 1, json.dumps(res.as_dict()), now2, qid),
                )
                drained += 1
            elif int(attempts or 0) + 1 < int(max_att or 5) and res.code in ("RATE_LIMITED", "FREE_QUOTA_EXHAUSTED"):
                conn.execute(
                    "UPDATE llm_deferred_queue SET attempts = ?, not_before = ?, last_error = ?, updated_at = ? WHERE id = ?",
                    (int(attempts or 0) + 1, now2 + 60.0, str(res.error or res.code or ""), now2, qid),
                )
                requeued += 1
            else:
                conn.execute(
                    "UPDATE llm_deferred_queue SET status = 'FAILED', attempts = ?, last_error = ?, updated_at = ? WHERE id = ?",
                    (int(attempts or 0) + 1, str(res.error or "DEFERRED_FAILED"), now2, qid),
                )
                failed += 1
            conn.commit()
    return {"drained": drained, "requeued": requeued, "failed": failed}
