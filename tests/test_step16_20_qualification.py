"""Steps 16–20 tests: pack tiers, hybrid disconnect, tenant closure, evolution & G0–G13 gate rule."""

from __future__ import annotations

import pytest

from core.release.qualification_contracts import (
    REQUIRED_GATES,
    HybridNodeState,
    TechEvolutionRegistry,
    TechProposal,
    close_tenant_records,
    evaluate_release_gates,
    verified_pack_tier,
)


def test_step16_pack_tier_never_overclaims() -> None:
    assert verified_pack_tier(listed=True, has_templates=True, implemented=True, e2e_integrations_passed=False, real_customer_compliance_validated=False) == "T2"
    assert verified_pack_tier(listed=True, has_templates=True, implemented=True, e2e_integrations_passed=True, real_customer_compliance_validated=False) == "T3"
    assert verified_pack_tier(listed=True, has_templates=True, implemented=True, e2e_integrations_passed=True, real_customer_compliance_validated=True) == "T4"


def test_step17_hybrid_disconnect_safe_state_and_resume() -> None:
    node = HybridNodeState("edge_in_1", preserved_evidence_ids=["ev_1"])
    node.disconnect()
    assert node.mode == "SAFE_STATE"
    assert node.can_execute(requires_fresh_auth=True) == (False, "SAFE_STATE_CONTROL_LINK_DOWN")
    assert node.preserved_evidence_ids == ["ev_1"]
    node.reconnect()
    assert node.mode == "CONNECTED"
    assert node.can_execute(requires_fresh_auth=True) == (True, "ALLOWED")


def test_step18_tenant_closure_proves_deletion_and_legal_retention() -> None:
    rep = close_tenant_records(
        tenant_id="tnt_close",
        mutable_keys={"profile", "cache", "ev_1"},
        retained_legal_evidence_keys={"ev_1"},
    )
    assert rep["deleted_keys"] == ["cache", "profile"]
    assert rep["retained_for_legal_audit"] == ["ev_1"]


def test_step19_evolution_never_auto_installs_and_rolls_back() -> None:
    reg = TechEvolutionRegistry()
    with pytest.raises(PermissionError, match="owner approval"):
        reg.install(TechProposal("adapter_x", "1.0.0", "MIT", owner_approved=False))
    reg.install(TechProposal("adapter_x", "1.0.0", "MIT", owner_approved=True))
    reg.install(TechProposal("adapter_x", "2.0.0", "MIT", owner_approved=True))
    assert reg.rollback("adapter_x") == "1.0.0"


def test_step20_gates_reject_local_or_mocked_only_evidence() -> None:
    assert len(REQUIRED_GATES) == 14
    res = evaluate_release_gates({"G0": "LOCAL", "G1": "MOCKED", "G2": "STAGING", "G3": "PILOT"})
    assert res["G0"] == "NOT_PASSED"
    assert res["G1"] == "NOT_PASSED"
    assert res["G2"] == "PASSED"
    assert res["G3"] == "PASSED"
    assert res["G13"] == "NOT_PASSED"
