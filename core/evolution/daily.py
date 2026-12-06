"""Daily self-improvement run.

One governed pass per day. Proposals only — nothing is activated without two
humans. Protected evaluation/gate/authority files are refused by the loop. A
failed run is not retried in a loop; it is recorded for the owner.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from core.db import db
from core.evolution.loop import SelfImprovementLoop
from core.free_tier_guard import check_free_tier
from core.model_catalog import registry_snapshot

_API_KEY_ENV_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "XAI_API_KEY",
    "OLLAMA_BASE_URL",
    "OLLAMA_HOST",
    "VLLM_BASE_URL",
    "LLAMACPP_BASE_URL",
    "LOCAL_LLM_BASE_URL",
    "ZONATA_OPENAI_COMPAT_API_KEY",
)


def _has_configured_model() -> bool:
    """Return True only when an explicit model provider/key or endpoint is configured."""
    snap = registry_snapshot()
    default = snap.get("default") or {}
    provider = str(default.get("provider") or "NOT_CONFIGURED").strip()
    model = str(default.get("model") or "NOT_CONFIGURED").strip()
    if provider.upper() != "NOT_CONFIGURED" and model.upper() != "NOT_CONFIGURED":
        return True
    env_prov = str(os.environ.get("ZONATA_LLM_PROVIDER") or os.environ.get("ZONATA_MODEL_PROVIDER") or "").strip()
    if env_prov and env_prov.upper() not in ("NOT_CONFIGURED", "EMBEDDED_FREE", "NONE"):
        return True
    return any(bool(str(os.environ.get(var) or "").strip()) for var in _API_KEY_ENV_VARS)


class DailySelfImprovement:
    def __init__(self, loop: Optional[SelfImprovementLoop] = None):
        self.loop = loop or SelfImprovementLoop()
        self._ensure_table()

    def _ensure_table(self) -> None:
        with db.get_connection() as conn:
            if hasattr(db, "pg_tables_ready") and db.pg_tables_ready(
                conn, "evolution_daily_runs", "evolution_daily_tenant_runs"
            ):
                return
            if getattr(db, "dialect", "sqlite") == "postgresql":
                return
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS evolution_daily_runs (
                    run_day TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    proposed INTEGER NOT NULL DEFAULT 0,
                    refused INTEGER NOT NULL DEFAULT 0,
                    detail TEXT,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS evolution_daily_tenant_runs (
                    run_day TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    model_status TEXT NOT NULL DEFAULT 'NOT_CONFIGURED',
                    status TEXT NOT NULL,
                    proposed INTEGER NOT NULL DEFAULT 0,
                    refused INTEGER NOT NULL DEFAULT 0,
                    detail TEXT,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (run_day, tenant_id)
                )
                """
            )
            conn.commit()

    def _day(self, now: Optional[float]) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(now if now is not None else time.time()))

    def last_run(self, day: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            if tenant_id is not None:
                row = conn.execute(
                    "SELECT * FROM evolution_daily_tenant_runs WHERE run_day = ? AND tenant_id = ?",
                    (day, str(tenant_id)),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM evolution_daily_runs WHERE run_day = ?", (day,)
                ).fetchone()
        return dict(row) if row else None

    def run(
        self,
        failures: List[Dict[str, Any]],
        company_id: Optional[str] = None,
        now: Optional[float] = None,
        tenant_id: Optional[str] = None,
        check_model_config: bool = False,
    ) -> Dict[str, Any]:
        day = self._day(now)
        if tenant_id is None and not check_model_config:
            existing = self.last_run(day)
            if existing:
                return {"status": "ALREADY_RUN", "day": day, "previous": existing}

            result = self.loop.tick(failures, company_id=company_id)
            with db.get_connection() as conn:
                conn.execute(
                    "INSERT INTO evolution_daily_runs (run_day, status, proposed, refused, detail, created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (
                        day,
                        result.get("status", "UNKNOWN"),
                        int(result.get("proposed", 0)),
                        int(result.get("refused", 0)),
                        str(result.get("reason") or ""),
                        time.time(),
                    ),
                )
                conn.commit()
            return {"day": day, **result}

        tid = str(tenant_id or "default")
        tier = check_free_tier()
        idempotency_key = f"{day}:{tid}"
        with db.get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO evolution_daily_tenant_runs "
                "(run_day, tenant_id, model_status, status, proposed, refused, detail, created_at) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (run_day, tenant_id) DO NOTHING",
                (day, tid, "NOT_CONFIGURED", "RUNNING", 0, 0, "in_progress", time.time()),
            )
            conn.commit()
            claimed = getattr(cur, "rowcount", 0) == 1
        if not claimed:
            existing = self.last_run(day, tenant_id=tid)
            return {
                "status": "ALREADY_RUN",
                "day": day,
                "tenant_id": tid,
                "idempotency_key": idempotency_key,
                "model_status": (existing or {}).get("model_status") or "NOT_CONFIGURED",
                "free_tier": tier,
                "previous": existing,
            }

        if not _has_configured_model():
            detail = "No language model configured"
            with db.get_connection() as conn:
                conn.execute(
                    "UPDATE evolution_daily_tenant_runs SET model_status = ?, status = ?, detail = ? "
                    "WHERE run_day = ? AND tenant_id = ?",
                    ("NOT_CONFIGURED", "NOT_CONFIGURED", detail, day, tid),
                )
                conn.commit()
            return {
                "day": day,
                "tenant_id": tid,
                "idempotency_key": idempotency_key,
                "status": "NOT_CONFIGURED",
                "model_status": "NOT_CONFIGURED",
                "proposed": 0,
                "refused": 0,
                "reason": detail,
                "free_tier": tier,
            }

        result = self.loop.tick(failures, company_id=company_id)
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE evolution_daily_tenant_runs "
                "SET model_status = ?, status = ?, proposed = ?, refused = ?, detail = ? "
                "WHERE run_day = ? AND tenant_id = ?",
                (
                    "CONFIGURED",
                    result.get("status", "UNKNOWN"),
                    int(result.get("proposed", 0)),
                    int(result.get("refused", 0)),
                    str(result.get("reason") or ""),
                    day,
                    tid,
                ),
            )
            conn.commit()
        return {
            "day": day,
            "tenant_id": tid,
            "idempotency_key": idempotency_key,
            "model_status": "CONFIGURED",
            "free_tier": tier,
            **result,
        }
