"""ZONATA Action Autonomy Ladder (L0-L3) & Shadow Mode Comparison (Step 2).

- L0: Draft only (never executes)
- L1: Ask owner before executing
- L2: Act and report
- L3: Autonomous within policy & budget
Invariants:
- Only the human OWNER may raise an action type's autonomy level.
- Any failure automatically lowers the autonomy level by one step (floor L0).
- Shadow mode executes zero side effects and records comparison against expected.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, List, Tuple

from core.authority.types import PrincipalType, Rule15Violation


class ActionAutonomyTier(IntEnum):
    L0_DRAFT = 0
    L1_ASK = 1
    L2_ACT_AND_REPORT = 2
    L3_AUTONOMOUS = 3


@dataclass
class ShadowRunRecord:
    tenant_id: str
    capability: str
    proposed_output: Dict[str, Any]
    expected_output: Dict[str, Any]
    matched: bool
    side_effects_executed: int
    recorded_at: float = field(default_factory=time.time)


class ActionAutonomyRegistry:
    """Tracks per-(tenant, action_type) autonomy tiers and shadow-mode comparisons."""

    def __init__(self) -> None:
        self._tiers: Dict[Tuple[str, str], ActionAutonomyTier] = {}
        self._shadow_runs: List[ShadowRunRecord] = []

    def get_tier(self, tenant_id: str, action_type: str) -> ActionAutonomyTier:
        return self._tiers.get((tenant_id, action_type), ActionAutonomyTier.L0_DRAFT)

    def set_tier(
        self,
        tenant_id: str,
        action_type: str,
        new_tier: ActionAutonomyTier,
        *,
        actor_type: str,
    ) -> ActionAutonomyTier:
        current = self.get_tier(tenant_id, action_type)
        if new_tier > current and actor_type != PrincipalType.OWNER.value:
            raise Rule15Violation(
                f"Only OWNER may raise autonomy tier for '{action_type}' ({current.name} -> {new_tier.name}); got '{actor_type}'."
            )
        self._tiers[(tenant_id, action_type)] = new_tier
        return new_tier

    def record_failure(self, tenant_id: str, action_type: str) -> ActionAutonomyTier:
        current = self.get_tier(tenant_id, action_type)
        lowered = ActionAutonomyTier(max(0, int(current) - 1))
        self._tiers[(tenant_id, action_type)] = lowered
        return lowered

    def record_shadow_comparison(
        self,
        *,
        tenant_id: str,
        capability: str,
        proposed_output: Dict[str, Any],
        expected_output: Dict[str, Any],
    ) -> ShadowRunRecord:
        rec = ShadowRunRecord(
            tenant_id=tenant_id,
            capability=capability,
            proposed_output=dict(proposed_output),
            expected_output=dict(expected_output),
            matched=(proposed_output == expected_output),
            side_effects_executed=0,
        )
        self._shadow_runs.append(rec)
        return rec

    def shadow_runs(self, tenant_id: str, capability: str) -> List[ShadowRunRecord]:
        return [r for r in self._shadow_runs if r.tenant_id == tenant_id and r.capability == capability]
