"""ZONATA Step 6 — Co-Worker Decision Router, Recovery Ladder & Versioned Playbooks.

Invariants:
- Policy removes forbidden methods FIRST. A model may propose, NEVER permit.
- Rank allowed methods strictly: official_api > mcp_a2a > cli > browser > desktop_vision > human.
- Recovery ladder: bounded_retry -> repair -> next_allowed_method (requires fresh auth)
  -> replan -> escalate. DENIAL or REJECTION is FINAL (never retries around denial).
- Verified successful runs become versioned repeatable Playbooks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

METHOD_PRIORITY = {
    "official_api": 1,
    "mcp_a2a": 2,
    "cli": 3,
    "browser": 4,
    "desktop_vision": 5,
    "human": 6,
}


class RecoveryStep(str, Enum):
    BOUNDED_RETRY = "bounded_retry"
    REPAIR = "repair"
    NEXT_ALLOWED_METHOD = "next_allowed_method"
    REPLAN = "replan"
    ESCALATE = "escalate"
    STOP_FINAL = "stop_final"


@dataclass(frozen=True)
class ExecutionCandidate:
    method: str  # key in METHOD_PRIORITY
    policy_allowed: bool
    verified_success_rate: float = 0.0
    risk_score: float = 0.0  # lower is safer
    reversible: bool = True
    cost_usd: float = 0.0
    latency_ms: float = 0.0


@dataclass(frozen=True)
class RecoveryDecision:
    step: RecoveryStep
    requires_new_authorization: bool
    reason: str


@dataclass
class Playbook:
    playbook_id: str
    tenant_id: str
    capability: str
    version: int
    method: str
    steps: List[str]
    verified: bool
    created_at: float = field(default_factory=time.time)


class CoworkerDecisionRouter:
    """Policy-first execution router, fail-closed recovery ladder, and DB-backed playbook store."""

    def __init__(self, persist: bool = True) -> None:
        self._persist = persist
        self._playbooks: Dict[str, List[Playbook]] = {}

    def _ensure_table(self, conn: Any) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS coworker_playbooks (
                playbook_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL DEFAULT '',
                capability TEXT NOT NULL,
                version INTEGER NOT NULL,
                method TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                evidence_id TEXT,
                created_at DOUBLE PRECISION NOT NULL
            )
            """
        )

    def select_method(self, candidates: List[ExecutionCandidate]) -> Optional[ExecutionCandidate]:
        """Filters out policy-forbidden candidates FIRST, then ranks by preference/safety."""
        allowed = [c for c in candidates if c.policy_allowed and c.method in METHOD_PRIORITY]
        if not allowed:
            return None
        allowed.sort(
            key=lambda c: (
                METHOD_PRIORITY[c.method],
                -c.verified_success_rate,
                c.risk_score,
                0 if c.reversible else 1,
                c.cost_usd,
                c.latency_ms,
            )
        )
        return allowed[0]

    def next_recovery_step(
        self,
        *,
        outcome: str,
        retries_used: int,
        max_retries: int = 2,
        repair_attempted: bool = False,
        has_next_allowed_method: bool = False,
        replan_attempted: bool = False,
    ) -> RecoveryDecision:
        low = outcome.lower().strip()
        if low in ("policy_denial", "owner_rejection", "denied", "rejected", "captcha_required"):
            return RecoveryDecision(
                step=RecoveryStep.STOP_FINAL,
                requires_new_authorization=False,
                reason=f"Outcome '{outcome}' is final; never bypass denial, rejection, or CAPTCHA.",
            )
        if retries_used < max_retries:
            return RecoveryDecision(RecoveryStep.BOUNDED_RETRY, False, "Transient failure within retry bound")
        if not repair_attempted:
            return RecoveryDecision(RecoveryStep.REPAIR, False, "Attempt bounded repair in sandbox")
        if has_next_allowed_method:
            return RecoveryDecision(
                RecoveryStep.NEXT_ALLOWED_METHOD,
                True,
                "Switch to next allowed method with fresh authorization",
            )
        if not replan_attempted:
            return RecoveryDecision(RecoveryStep.REPLAN, True, "Replan mission DAG")
        return RecoveryDecision(RecoveryStep.ESCALATE, True, "Escalate to human owner")

    def save_verified_playbook(
        self,
        *,
        tenant_id: str,
        capability: str,
        method: str,
        steps: List[str],
        verified: bool,
        company_id: str = "",
        evidence_id: Optional[str] = None,
    ) -> Playbook:
        if not verified:
            raise ValueError("Only independently verified runs may be saved as Playbooks.")
        if not tenant_id:
            raise ValueError("tenant_id is mandatory for saving Playbooks.")
        import json as _json
        import logging as _logging
        import uuid as _uuid
        key = (tenant_id, company_id, capability)
        next_ver = len(self._playbooks.get(key, [])) + 1
        pb_id = f"pb_{_uuid.uuid4().hex}"
        if self._persist:
            from core.db import db
            with db.get_connection() as conn:
                self._ensure_table(conn)
                row = conn.execute(
                    "SELECT MAX(version) FROM coworker_playbooks WHERE tenant_id = ? AND company_id = ? AND capability = ?",
                    (tenant_id, company_id, capability),
                ).fetchone()
                if row and row[0] is not None:
                    next_ver = max(next_ver, int(row[0]) + 1)
                now = time.time()
                conn.execute(
                    """
                    INSERT INTO coworker_playbooks
                    (playbook_id, tenant_id, company_id, capability, version, method, steps_json, verified, evidence_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (pb_id, tenant_id, company_id, capability, next_ver, method, _json.dumps(list(steps)), evidence_id, now),
                )
                conn.commit()
                pb = Playbook(
                    playbook_id=pb_id, tenant_id=tenant_id, capability=capability,
                    version=next_ver, method=method, steps=list(steps), verified=True, created_at=now,
                )
                self._playbooks.setdefault(key, []).append(pb)
                return pb
        versions = self._playbooks.setdefault(key, [])
        pb = Playbook(
            playbook_id=pb_id,
            tenant_id=tenant_id,
            capability=capability,
            version=next_ver,
            method=method,
            steps=list(steps),
            verified=True,
        )
        versions.append(pb)
        return pb

    def list_playbooks(self, tenant_id: str, capability: Optional[str] = None, company_id: str = "") -> List[Playbook]:
        if not tenant_id:
            return []
        if self._persist:
            import json as _json
            from core.db import db
            with db.get_connection() as conn:
                self._ensure_table(conn)
                if capability:
                    rows = conn.execute(
                        """SELECT playbook_id, tenant_id, capability, version, method, steps_json, verified, created_at
                           FROM coworker_playbooks WHERE tenant_id = ? AND company_id = ? AND capability = ? ORDER BY version ASC""",
                        (tenant_id, company_id, capability),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """SELECT playbook_id, tenant_id, capability, version, method, steps_json, verified, created_at
                           FROM coworker_playbooks WHERE tenant_id = ? AND company_id = ? ORDER BY capability, version ASC""",
                        (tenant_id, company_id),
                    ).fetchall()
            return [
                Playbook(
                    playbook_id=str(r[0]), tenant_id=str(r[1]), capability=str(r[2]),
                    version=int(r[3]), method=str(r[4]), steps=_json.loads(r[5] or "[]"),
                    verified=bool(r[6]), created_at=float(r[7] or 0.0),
                )
                for r in rows
            ]
        if capability:
            return list(self._playbooks.get((tenant_id, company_id, capability), []))
        out: List[Playbook] = []
        for (t, c, _cap), vals in self._playbooks.items():
            if t == tenant_id and c == company_id:
                out.extend(vals)
        return out

    def get_latest_playbook(self, tenant_id: str, capability: str, company_id: str = "") -> Optional[Playbook]:
        pbs = self.list_playbooks(tenant_id, capability, company_id=company_id)
        return pbs[-1] if pbs else None
