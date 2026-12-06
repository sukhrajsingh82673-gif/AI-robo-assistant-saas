"""Daily self-improvement run.

One governed pass per day. Proposals only — nothing is activated without two
humans. Protected evaluation/gate/authority files are refused by the loop. A
failed run is not retried in a loop; it is recorded for the owner.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from core.db import db
from core.evolution.loop import SelfImprovementLoop


class DailySelfImprovement:
    def __init__(self, loop: Optional[SelfImprovementLoop] = None):
        self.loop = loop or SelfImprovementLoop()
        self._ensure_table()

    def _ensure_table(self) -> None:
        with db.get_connection() as conn:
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
            conn.commit()

    def _day(self, now: Optional[float]) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(now if now is not None else time.time()))

    def last_run(self, day: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM evolution_daily_runs WHERE run_day = ?", (day,)
            ).fetchone()
        return dict(row) if row else None

    def run(
        self,
        failures: List[Dict[str, Any]],
        company_id: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        day = self._day(now)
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
