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
    """Policy-first execution router, fail-closed recovery ladder, and playbook store."""

    def __init__(self) -> None:
        self._playbooks: Dict[str, List[Playbook]] = {}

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
    ) -> Playbook:
        if not verified:
            raise ValueError("Only independently verified runs may be saved as Playbooks.")
        key = f"{tenant_id}:{capability}"
        versions = self._playbooks.setdefault(key, [])
        pb = Playbook(
            playbook_id=f"pb_{capability}_v{len(versions) + 1}",
            tenant_id=tenant_id,
            capability=capability,
            version=len(versions) + 1,
            method=method,
            steps=list(steps),
            verified=True,
        )
        versions.append(pb)
        return pb
