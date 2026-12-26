"""Step 6 tests: Decision Router policy-first ranking, final denials, fresh auth & verified playbooks."""

from __future__ import annotations

import pytest

from core.coworker.decision_router import (
    CoworkerDecisionRouter,
    ExecutionCandidate,
    RecoveryStep,
)


def test_decision_router_filters_policy_first_then_ranks_hierarchy() -> None:
    router = CoworkerDecisionRouter()
    chosen = router.select_method([
        ExecutionCandidate("official_api", policy_allowed=False, verified_success_rate=1.0),
        ExecutionCandidate("desktop_vision", policy_allowed=True, verified_success_rate=0.99),
        ExecutionCandidate("cli", policy_allowed=True, verified_success_rate=0.80),
        ExecutionCandidate("mcp_a2a", policy_allowed=True, verified_success_rate=0.70),
    ])
    assert chosen is not None and chosen.method == "mcp_a2a"
    assert router.select_method([ExecutionCandidate("official_api", policy_allowed=False)]) is None


def test_recovery_ladder_denial_and_captcha_are_final() -> None:
    router = CoworkerDecisionRouter()
    for final in ("policy_denial", "owner_rejection", "denied", "rejected", "captcha_required"):
        dec = router.next_recovery_step(outcome=final, retries_used=0, has_next_allowed_method=True)
        assert dec.step == RecoveryStep.STOP_FINAL

    assert router.next_recovery_step(outcome="timeout", retries_used=0).step == RecoveryStep.BOUNDED_RETRY
    assert router.next_recovery_step(outcome="timeout", retries_used=2).step == RecoveryStep.REPAIR
    nxt = router.next_recovery_step(outcome="timeout", retries_used=2, repair_attempted=True, has_next_allowed_method=True)
    assert nxt.step == RecoveryStep.NEXT_ALLOWED_METHOD and nxt.requires_new_authorization is True
    assert router.next_recovery_step(outcome="timeout", retries_used=2, repair_attempted=True, has_next_allowed_method=False).step == RecoveryStep.REPLAN
    assert router.next_recovery_step(outcome="timeout", retries_used=2, repair_attempted=True, has_next_allowed_method=False, replan_attempted=True).step == RecoveryStep.ESCALATE


def test_only_verified_runs_become_versioned_playbooks() -> None:
    router = CoworkerDecisionRouter()
    with pytest.raises(ValueError):
        router.save_verified_playbook(tenant_id="t1", capability="deploy", method="cli", steps=["push"], verified=False)
    pb1 = router.save_verified_playbook(tenant_id="t1", capability="deploy", method="cli", steps=["build", "verify"], verified=True)
    pb2 = router.save_verified_playbook(tenant_id="t1", capability="deploy", method="official_api", steps=["deploy", "verify"], verified=True)
    assert (pb1.version, pb2.version) == (1, 2)
