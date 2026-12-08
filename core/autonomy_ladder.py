"""Phase 5 autonomy ladder (A0-A4) built on top of ``core.autonomy_governor``.

The governor owns *enforcement* (an employee may not exceed its level). This
module owns *progression*: evidence-based, human-authorized promotion and
immediate demotion, with a persisted audit trail and no self-elevation.

A0 shadow    -> governor LEVEL_0 (observe only)
A1 recommend -> governor LEVEL_1 (human approves every mutation)
A2 reversible-> governor LEVEL_2 (read-only / reversible work)
A3 approved  -> governor LEVEL_3 (pre-approved bounded workflows, <= $500)
A4 autonomy  -> governor LEVEL_4 (multi-step missions under spend caps)
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.autonomy_governor import AutonomyGovernor, AutonomyViolationError
from core.db import db

LADDER_ORDER = ["A0", "A1", "A2", "A3", "A4"]
GOVERNOR_LEVEL = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}

PROMOTION_MIN_SUCCESSFUL_RUNS = 20
PROMOTION_MIN_DAYS_OBSERVED = 14

_LADDER_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS autonomy_ladder_state (
        tenant_id TEXT NOT NULL,
        employee_id TEXT NOT NULL,
        level_code TEXT NOT NULL DEFAULT 'A0',
        evidence_json TEXT NOT NULL DEFAULT '{}',
        updated_at REAL NOT NULL,
        PRIMARY KEY (tenant_id, employee_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS autonomy_ladder_events (
        event_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        employee_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        from_level TEXT,
        to_level TEXT NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        evidence_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ladder_events_emp ON autonomy_ladder_events(tenant_id, employee_id, created_at)",
]


class AutonomyLadderError(PermissionError):
    """Raised when a ladder transition violates policy."""


def _now() -> float:
    return time.time()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class AutonomyLadder:
    def __init__(self, governor: Optional[AutonomyGovernor] = None):
        self.governor = governor or AutonomyGovernor()
        self._init_db()

    def _init_db(self) -> None:
        with db.get_connection() as conn:
            if db.is_postgresql() and db.pg_tables_ready(conn, "autonomy_ladder_state", "autonomy_ladder_events"):
                return
            for statement in _LADDER_SCHEMA:
                conn.execute(statement)
            conn.commit()

    # ---------------------------------------------------------------- state
    def current(self, tenant_id: str, employee_id: str) -> str:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT level_code FROM autonomy_ladder_state WHERE tenant_id=? AND employee_id=?",
                (tenant_id, employee_id),
            ).fetchone()
        return row["level_code"] if row else "A0"

    def _persist_state(self, tenant_id: str, employee_id: str, level_code: str, evidence: Dict[str, Any]) -> None:
        now = _now()
        with db.get_connection() as conn:
            existing = conn.execute(
                "SELECT 1 FROM autonomy_ladder_state WHERE tenant_id=? AND employee_id=?",
                (tenant_id, employee_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE autonomy_ladder_state SET level_code=?, evidence_json=?, updated_at=? "
                    "WHERE tenant_id=? AND employee_id=?",
                    (level_code, _json(evidence), now, tenant_id, employee_id),
                )
            else:
                conn.execute(
                    "INSERT INTO autonomy_ladder_state (tenant_id, employee_id, level_code, evidence_json, "
                    "updated_at) VALUES (?,?,?,?,?)",
                    (tenant_id, employee_id, level_code, _json(evidence), now),
                )
            conn.commit()

    def _record_event(
        self,
        tenant_id: str,
        employee_id: str,
        event_type: str,
        from_level: Optional[str],
        to_level: str,
        actor: str,
        reason: str,
        evidence: Dict[str, Any],
    ) -> None:
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO autonomy_ladder_events (event_id, tenant_id, employee_id, event_type, "
                "from_level, to_level, actor, reason, evidence_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    f"lad_{uuid.uuid4().hex}",
                    tenant_id,
                    employee_id,
                    event_type,
                    from_level,
                    to_level,
                    actor,
                    reason or "",
                    _json(evidence),
                    _now(),
                ),
            )
            conn.commit()

    def history(self, tenant_id: str, employee_id: str) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM autonomy_ladder_events WHERE tenant_id=? AND employee_id=? ORDER BY created_at",
                (tenant_id, employee_id),
            ).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            event["evidence"] = _loads(event.pop("evidence_json", "{}"), {})
            events.append(event)
        return events

    # ----------------------------------------------------------- evaluation
    @staticmethod
    def evaluate_promotion(evidence: Dict[str, Any]) -> Dict[str, Any]:
        evidence = evidence or {}
        blockers: List[str] = []
        if int(evidence.get("successful_runs", 0)) < PROMOTION_MIN_SUCCESSFUL_RUNS:
            blockers.append(
                f"successful_runs {int(evidence.get('successful_runs', 0))} < {PROMOTION_MIN_SUCCESSFUL_RUNS}"
            )
        if float(evidence.get("days_observed", 0)) < PROMOTION_MIN_DAYS_OBSERVED:
            blockers.append(
                f"days_observed {float(evidence.get('days_observed', 0))} < {PROMOTION_MIN_DAYS_OBSERVED}"
            )
        if int(evidence.get("incidents", 0)) > 0:
            blockers.append("open incidents must be zero")
        if int(evidence.get("policy_violations", 0)) > 0:
            blockers.append("policy violations must be zero")
        if not bool(evidence.get("owner_signoff", False)):
            blockers.append("owner sign-off is required")
        return {"eligible": not blockers, "blockers": blockers}

    # ------------------------------------------------------------ promotion
    def promote(
        self,
        tenant_id: str,
        employee_id: str,
        to_level: str,
        evidence: Dict[str, Any],
        authorized_by: str,
        reason: str = "",
    ) -> Dict[str, Any]:
        if to_level not in LADDER_ORDER:
            raise AutonomyLadderError(f"unknown ladder level: {to_level}")
        if not authorized_by or authorized_by == employee_id:
            raise AutonomyLadderError("self-elevation is forbidden; a human authorizer is required")
        current = self.current(tenant_id, employee_id)
        if LADDER_ORDER.index(to_level) != LADDER_ORDER.index(current) + 1:
            raise AutonomyLadderError(
                f"promotion must advance exactly one level (current {current}, requested {to_level})"
            )
        verdict = self.evaluate_promotion(evidence)
        if not verdict["eligible"]:
            raise AutonomyLadderError("promotion criteria not met: " + "; ".join(verdict["blockers"]))
        governor_level = GOVERNOR_LEVEL[to_level]
        self.governor.set_employee_autonomy(
            employee_id, tenant_id, governor_level, governor_level, authorized_by
        )
        self._persist_state(tenant_id, employee_id, to_level, evidence)
        self._record_event(
            tenant_id, employee_id, "PROMOTED", current, to_level, authorized_by, reason, evidence
        )
        return {"status": "PROMOTED", "employee_id": employee_id, "from": current, "to": to_level}

    # ------------------------------------------------------------- demotion
    def demote(
        self,
        tenant_id: str,
        employee_id: str,
        to_level: str,
        reason: str,
        authorized_by: str,
    ) -> Dict[str, Any]:
        if to_level not in LADDER_ORDER:
            raise AutonomyLadderError(f"unknown ladder level: {to_level}")
        if not authorized_by:
            raise AutonomyLadderError("a human authorizer is required for demotion")
        current = self.current(tenant_id, employee_id)
        if LADDER_ORDER.index(to_level) >= LADDER_ORDER.index(current):
            raise AutonomyLadderError(f"demotion must lower the level (current {current}, requested {to_level})")
        if not reason:
            raise AutonomyLadderError("demotion requires a reason")
        governor_level = GOVERNOR_LEVEL[to_level]
        self.governor.set_employee_autonomy(
            employee_id, tenant_id, governor_level, governor_level, authorized_by
        )
        self._persist_state(tenant_id, employee_id, to_level, {"reason": reason})
        self._record_event(
            tenant_id, employee_id, "DEMOTED", current, to_level, authorized_by, reason, {"reason": reason}
        )
        return {"status": "DEMOTED", "employee_id": employee_id, "from": current, "to": to_level}

    # ---------------------------------------------------------- enforcement
    def verify_action(
        self,
        employee_id: str,
        action_type: str,
        is_mutating: bool,
        spend_usd: float = 0.0,
    ) -> bool:
        return self.governor.verify_action_autonomy(employee_id, action_type, is_mutating, float(spend_usd))

    def governor_level(self, level_code: str) -> int:
        return GOVERNOR_LEVEL[level_code]


__all__ = [
    "AutonomyLadder",
    "AutonomyLadderError",
    "AutonomyViolationError",
    "GOVERNOR_LEVEL",
    "LADDER_ORDER",
]
