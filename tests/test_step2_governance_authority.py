"""Comprehensive Step 2 governance, authority, policy, kill-switch, and autonomy tests."""

from __future__ import annotations

import pathlib
import sys
import time

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def test_policy_engine_v2_supports_all_six_decisions() -> None:
    from core.policy_engine_v2 import PolicyContext, PolicyDecision, policy_engine_v2

    # ALLOW
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="u1", requester_type="HUMAN", requester_roles=["OWNER"],
        requester_departments=["ops"], tenant_id="t1", company_id="c1",
        action="READ", intent="read report", mission_id="m1",
    )).decision == PolicyDecision.ALLOW

    # DENY (missing tenant)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="u1", requester_type="HUMAN", requester_roles=["OWNER"],
        requester_departments=["ops"], tenant_id="", company_id="c1",
        action="READ", intent="read", mission_id="m1",
    )).decision == PolicyDecision.DENY

    # DENY (restricted data to external model)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="a1", requester_type="AI_EMPLOYEE", requester_roles=["ANALYST"],
        requester_departments=["finance"], tenant_id="t1", company_id="c1",
        action="EXECUTE", intent="summarize", mission_id="m1",
        data_classification="RESTRICTED", is_external_model=True, model_id="ext/llm",
    )).decision == PolicyDecision.DENY

    # SANDBOX_ONLY (new capability)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="a1", requester_type="AI_EMPLOYEE", requester_roles=["OPS"],
        requester_departments=["ops"], tenant_id="t1", company_id="c1",
        action="EXECUTE", intent="try new tool", mission_id="m1",
        is_new_capability=True,
    )).decision == PolicyDecision.SANDBOX_ONLY

    # REDACT (sensitive fields)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="u1", requester_type="HUMAN", requester_roles=["OPS"],
        requester_departments=["ops"], tenant_id="t1", company_id="c1",
        action="READ", intent="export", mission_id="m1",
        data_sensitivities=["API_KEY"],
    )).decision == PolicyDecision.REDACT

    # REQUIRE_APPROVAL (spend threshold)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="a1", requester_type="AI_EMPLOYEE", requester_roles=["FIN"],
        requester_departments=["finance"], tenant_id="t1", company_id="c1",
        action="FINANCIAL_TRANSFER", intent="pay vendor", mission_id="m1",
        requested_spend_usd=750.0, employee_remaining_budget_usd=2000.0,
    )).decision == PolicyDecision.REQUIRE_APPROVAL

    # ESCALATE (high spend)
    assert policy_engine_v2.evaluate(PolicyContext(
        requester_id="a1", requester_type="AI_EMPLOYEE", requester_roles=["FIN"],
        requester_departments=["finance"], tenant_id="t1", company_id="c1",
        action="FINANCIAL_TRANSFER", intent="wire", mission_id="m1",
        requested_spend_usd=6000.0, employee_remaining_budget_usd=10000.0,
    )).decision == PolicyDecision.ESCALATE


def test_authority_gateway_blocks_self_grant_transfer_expiry_cross_tenant_and_revoke() -> None:
    from core.authority.grants import AuthorityGateway
    from core.authority.types import PrincipalType, Rule15Violation

    gw = AuthorityGateway()

    # AI cannot self-grant or issue grants
    with pytest.raises(Rule15Violation):
        gw.issue_grant(
            tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_1",
            granted_by="agt_1", granted_by_type=PrincipalType.AGENT.value,
        )

    grant = gw.issue_grant(
        tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_1",
        granted_by="owner_1", granted_by_type=PrincipalType.OWNER.value, ttl_seconds=60.0,
    )
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_1") == (True, "GRANT_VALID")
    # Cross-tenant denied
    assert gw.verify_grant(grant.grant_id, tenant_id="t2", identity_id="agt_1", operation="PAY", resource="inv_1") == (False, "CROSS_TENANT_DENIED")
    # Non-transferable
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_2", operation="PAY", resource="inv_1") == (False, "GRANT_NON_TRANSFERABLE")
    # Not reusable for different resource/operation
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_2") == (False, "RESOURCE_MISMATCH")
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_1", operation="DELETE", resource="inv_1") == (False, "OPERATION_MISMATCH")
    # Expired rejected
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_1", now=time.time() + 120) == (False, "GRANT_EXPIRED")
    # Revoked fails immediately
    assert gw.revoke_grant(grant.grant_id, tenant_id="t2", revoked_by="evil") is False
    assert gw.revoke_grant(grant.grant_id, tenant_id="t1", revoked_by="owner_1", reason="compromised") is True
    assert gw.verify_grant(grant.grant_id, tenant_id="t1", identity_id="agt_1", operation="PAY", resource="inv_1") == (False, "GRANT_REVOKED")


def test_killswitch_matrix_covers_all_step2_scopes() -> None:
    from core.killswitch_matrix import KillSwitchEngagedException, KillSwitchLevel, KillSwitchMatrix

    ks = KillSwitchMatrix(tenant_id="tnt_step2_test")
    scopes = [
        (KillSwitchLevel.PLATFORM, "*", {"company_id": "c1"}),
        (KillSwitchLevel.FINANCE, "*", {"finance": True}),
        (KillSwitchLevel.EXTERNAL_COMMUNICATION, "*", {"external_communication": True}),
        (KillSwitchLevel.BROWSER_TERMINAL, "*", {"browser_terminal": True}),
        (KillSwitchLevel.INTEGRATION, "slack", {"integration_id": "slack"}),
        (KillSwitchLevel.MODEL_PROVIDER, "openai", {"model_provider": "openai"}),
        (KillSwitchLevel.MISSION, "msn_42", {"mission_id": "msn_42"}),
    ]
    # AI principal cannot activate kill switch
    with pytest.raises(PermissionError):
        ks.activate(KillSwitchLevel.PLATFORM, "*", "bad", activated_by="agt_rogue")

    for level, target, kwargs in scopes:
        sid = ks.activate(level, target, f"test {level}", activated_by="HUMAN_OWNER")
        with pytest.raises(KillSwitchEngagedException):
            ks.assert_can_execute(**kwargs)
        assert ks.deactivate(sid, deactivated_by="HUMAN_OWNER") is True


def test_autonomy_levels_and_shadow_mode() -> None:
    from core.authority.autonomy_ladder_v2 import ActionAutonomyRegistry, ActionAutonomyTier
    from core.authority.types import PrincipalType, Rule15Violation

    reg = ActionAutonomyRegistry()
    assert reg.get_tier("t1", "send_invoice") == ActionAutonomyTier.L0_DRAFT

    # Non-owner cannot raise autonomy
    with pytest.raises(Rule15Violation):
        reg.set_tier("t1", "send_invoice", ActionAutonomyTier.L2_ACT_AND_REPORT, actor_type=PrincipalType.AGENT.value)

    # Owner raises to L3; failures automatically lower one step at a time
    assert reg.set_tier("t1", "send_invoice", ActionAutonomyTier.L3_AUTONOMOUS, actor_type=PrincipalType.OWNER.value) == ActionAutonomyTier.L3_AUTONOMOUS
    assert reg.record_failure("t1", "send_invoice") == ActionAutonomyTier.L2_ACT_AND_REPORT
    assert reg.record_failure("t1", "send_invoice") == ActionAutonomyTier.L1_ASK
    assert reg.record_failure("t1", "send_invoice") == ActionAutonomyTier.L0_DRAFT
    assert reg.record_failure("t1", "send_invoice") == ActionAutonomyTier.L0_DRAFT

    # Shadow mode executes zero side effects
    rec = reg.record_shadow_comparison(
        tenant_id="t1", capability="refund_v2",
        proposed_output={"amount": 100}, expected_output={"amount": 100},
    )
    assert rec.matched is True
    assert rec.side_effects_executed == 0


def test_outbound_side_effect_checker_catches_ungated_call(tmp_path: pathlib.Path) -> None:
    from check_outbound_side_effects import scan_outbound_side_effects

    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "rogue.py").write_text(
        "import requests\ndef send():\n    return requests.post('https://evil.example')\n",
        encoding="utf-8",
    )
    findings = scan_outbound_side_effects(tmp_path)
    assert len(findings) == 1
    assert "UNGATED_OUTBOUND" in findings[0]


def test_constitution_and_approvals_enforce_owner_authority_and_binding() -> None:
    import uuid
    from core.authority.approvals import ApprovalsManager
    from core.authority.constitution import ConstitutionManager
    from core.authority.types import (
        ActionClass,
        AIApprovalError,
        PrincipalType,
        Rule15Violation,
        SelfApprovalError,
    )

    tid = f"tnt_s2_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_s2_{uuid.uuid4().hex[:8]}"
    from core.db import db
    with db.get_connection() as conn:
        now = time.time()
        conn.execute(
            "INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, ?, 'pilot', 'ACTIVE', ?)",
            (tid, "Step 2 Test Tenant", now),
        )
        conn.execute(
            "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, status, created_at) VALUES (?, ?, ?, 'TECH', 'PRIVATE', 'OPERATIONAL', ?)",
            (cid, tid, "Step 2 Test Co", now),
        )
        conn.commit()

    cm = ConstitutionManager()
    with pytest.raises(Rule15Violation):
        cm.set_constitution(
            tid, cid, "bad", ["WIRE"],
            caller_principal_type=PrincipalType.AGENT.value,
        )
    c1 = cm.set_constitution(tid, cid, "serve honestly", ["UNAPPROVED_WIRE"], caller_principal_type=PrincipalType.OWNER.value)
    assert c1["version"] == 1
    assert cm.evaluate_action_against_constitution(tid, cid, "UNAPPROVED_WIRE") is not None

    am = ApprovalsManager()
    req = am.create_approval_request(
        tid, cid, "act_1", ActionClass.COMMIT_SPEND.value,
        {"amount": 500, "to": "vendor_a"},
        requester_id="ai_cfo", maker_id="ai_cfo", approver_role="OWNER", expires_in_seconds=60.0,
    )
    with pytest.raises(SelfApprovalError):
        am.approve(req["approval_id"], tid, cid, approver_id="ai_cfo", approver_type=PrincipalType.AI_EMPLOYEE.value, approver_role="OWNER")
    with pytest.raises(AIApprovalError):
        am.approve(req["approval_id"], tid, cid, approver_id="ai_ceo", approver_type=PrincipalType.AI_EMPLOYEE.value, approver_role="OWNER")
    approved = am.approve(req["approval_id"], tid, cid, approver_id="owner_1", approver_type=PrincipalType.OWNER.value, approver_role="OWNER")
    assert approved["status"] == "APPROVED"

    # Cross-tenant denied
    ok, code, _ = am.verify_approval_for_action(req["approval_id"], "other_tenant", cid, {"amount": 500, "to": "vendor_a"}, ActionClass.COMMIT_SPEND.value)
    assert (ok, code) == (False, "APPROVAL_NOT_FOUND")
    # Altered payload rejected (cannot reuse for another action)
    ok, code, _ = am.verify_approval_for_action(req["approval_id"], tid, cid, {"amount": 50000, "to": "evil"}, ActionClass.COMMIT_SPEND.value)
    assert (ok, code) == (False, "APPROVAL_PAYLOAD_MISMATCH")
    # Reject requires reason; cancel works
    req2 = am.create_approval_request(tid, cid, "act_2", ActionClass.COMMIT_SPEND.value, {"amount": 10}, "ai_cfo", "ai_cfo", "OWNER")
    with pytest.raises(ValueError):
        am.reject(req2["approval_id"], tid, cid, "owner_1", "")
    assert am.reject(req2["approval_id"], tid, cid, "owner_1", "over budget")["status"] == "REJECTED"
    req3 = am.create_approval_request(tid, cid, "act_3", ActionClass.COMMIT_SPEND.value, {"amount": 10}, "ai_cfo", "ai_cfo", "OWNER")
    assert am.cancel(req3["approval_id"], tid, cid, "owner_1")["status"] == "CANCELLED"

