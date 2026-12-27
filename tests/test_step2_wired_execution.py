"""Step 2 Part B PR 1: Real execution wiring & strict negative security tests.

Verifies:
1. Governed principals executing any side effect MUST supply a valid persisted
   AuthorityGateway grant; omitting grant_id fails closed (MISSING_AUTHORITY_GRANT).
2. Roles, departments, budget, data classification, external-model flag, and tool
   risk come strictly from server-side records/class — caller parameters cannot spoof them.
3. Stripe, Razorpay, and GitHub writes route through ActionGateway (kill switch,
   policy, approval, grant, evidence) with NO default tenant 'tnt_primary'.
4. Real HTTP API routes enforce auth on /api/approvals and respond honestly on /readyz.
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _seed_tenant_company(tid: str, cid: str) -> None:
    from core.db import db
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, ?, 'pilot', 'ACTIVE', ?)",
            (tid, f"Tenant {tid}", now),
        )
        conn.execute(
            "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, status, created_at) "
            "VALUES (?, ?, ?, 'TECH', 'PRIVATE', 'OPERATIONAL', ?)",
            (cid, tid, f"Co {cid}", now),
        )
        conn.commit()


def _make_env(tid: str, cid: str, **kw: Any) -> Any:
    from core.action_envelope import ActionEnvelope
    from core.authority.types import PrincipalType

    now = time.time()
    defaults = dict(
        action_id=f"act_{uuid.uuid4().hex[:8]}",
        tenant_id=tid, company_id=cid,
        mission_id="msn_test", workflow_id="wf_test",
        agent_id="agt_1", parent_agent_id=None,
        capability_id="", target="report_q4", intent="read",
        parameters_hash="h0", risk_class="LOW",
        authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=f"idk_{uuid.uuid4().hex[:8]}",
        deadline=now + 60.0, parent_action_id=None, causality_id="c0",
        created_at=now, expires_at=now + 60.0, parameters={},
        action_class="READ_INTERNAL", principal_type=PrincipalType.AGENT.value,
        principal_id="agt_1",
    )
    defaults.update(kw)
    return ActionEnvelope(**defaults)


def test_action_gateway_requires_grant_for_governed_side_effects_and_persists_grants() -> None:
    from core.action_gateway import action_gateway
    from core.authority.grants import AuthorityGateway
    from core.authority.types import PrincipalType
    from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix

    tid = f"tnt_w_{uuid.uuid4().hex[:8]}"
    other_tid = f"tnt_o_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_w_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)
    _seed_tenant_company(other_tid, f"cmp_o_{uuid.uuid4().hex[:8]}")

    # Negative: governed principal omitting grant_id on side effect MUST FAIL CLOSED
    for side_effect_cls in ("WRITE_INTERNAL", "EXTERNAL_API_WRITE", "COMMIT_SPEND"):
        env_no_grant = _make_env(tid, cid, action_class=side_effect_cls, target="res_1", parameters={})
        res_ng = action_gateway.evaluate_decision_gate(env_no_grant)
        assert res_ng.allowed is False
        assert res_ng.rule_id in ("MISSING_AUTHORITY_GRANT", "POLICY_REQUIRE_APPROVAL"), (
            f"{side_effect_cls} without grant_id unexpectedly returned {res_ng.rule_id}"
        )

    # Explicitly test WRITE_INTERNAL (no spend/approval requirement) hits MISSING_AUTHORITY_GRANT directly
    res_write = action_gateway.evaluate_decision_gate(
        _make_env(tid, cid, action_class="WRITE_INTERNAL", target="doc_1", parameters={})
    )
    assert res_write.allowed is False and res_write.rule_id == "MISSING_AUTHORITY_GRANT"

    gw = AuthorityGateway(persist=True)
    grant = gw.issue_grant(
        tenant_id=tid, identity_id="agt_1", operation="READ_INTERNAL",
        resource="report_q4", granted_by="owner_1", granted_by_type=PrincipalType.OWNER.value,
        ttl_seconds=120.0,
    )

    # Valid persisted grant -> ALLOWED
    env_ok = _make_env(tid, cid, intent="read q4 report", target="report_q4", parameters={"grant_id": grant.grant_id})
    res = action_gateway.evaluate_decision_gate(env_ok)
    assert res.allowed is True, f"Expected ALLOWED, got {res.rule_id}: {res.reason}"

    # Cross-tenant grant reuse -> DENIED
    res_xt = action_gateway.evaluate_decision_gate(
        _make_env(other_tid, cid, target="report_q4", parameters={"grant_id": grant.grant_id})
    )
    assert res_xt.allowed is False and res_xt.rule_id == "CROSS_TENANT_DENIED"

    # Non-transferable grant -> DENIED
    res_nt = action_gateway.evaluate_decision_gate(
        _make_env(tid, cid, agent_id="agt_2", principal_id="agt_2", target="report_q4", parameters={"grant_id": grant.grant_id})
    )
    assert res_nt.allowed is False and res_nt.rule_id == "GRANT_NON_TRANSFERABLE"

    # Revoked persisted grant -> DENIED
    assert gw.revoke_grant(grant.grant_id, tenant_id=tid, revoked_by="owner_1", reason="rotated") is True
    res_rev = action_gateway.evaluate_decision_gate(env_ok)
    assert res_rev.allowed is False and res_rev.rule_id == "GRANT_REVOKED"

    # SESSION, EXECUTION, DOMAIN, TOOL, and FINANCE kill switches enforced
    ks = KillSwitchMatrix(tenant_id=tid)
    scope_cases = [
        ("SESSION", "sess_1", {"parameters": {"session_id": "sess_1"}}),
        ("EXECUTION", "exec_1", {"parameters": {"execution_id": "exec_1"}}),
        ("DOMAIN", "example.com", {"parameters": {"domain": "example.com"}}),
        ("TOOL", "tool_1", {"parameters": {"tool_id": "tool_1"}}),
        ("FINANCE", "*", {"action_class": "COMMIT_SPEND", "spend_amount_minor_units": 5000}),
    ]
    for level_name, target_id, env_kw in scope_cases:
        scope_sid = ks.activate(level_name, target_id, f"halt {level_name}", activated_by="HUMAN_OWNER")
        try:
            res_scope = action_gateway.evaluate_decision_gate(_make_env(tid, cid, **env_kw))
            assert res_scope.allowed is False and res_scope.rule_id == "KILL_SWITCH_ACTIVE"
        finally:
            ks.deactivate(scope_sid, deactivated_by="HUMAN_OWNER")


def test_action_gateway_ignores_spoofed_caller_policy_parameters() -> None:
    from core.action_gateway import action_gateway

    tid = f"tnt_sp_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_sp_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)

    # 1. Caller lies about is_external_model=False & data_classification=PUBLIC on OpenAI model -> STILL DENIED
    res_ext = action_gateway.evaluate_decision_gate(_make_env(
        tid, cid, action_class="READ_INTERNAL", target="doc_1",
        parameters={"model_id": "openai/gpt-4o", "is_external_model": False, "data_classification": "PUBLIC"},
    ))
    assert res_ext.allowed is False and res_ext.rule_id == "POLICY_DENY"

    # 2. Caller lies about tool_risk_class=LOW_RISK on DELETE_DATA -> server treats as DESTRUCTIVE -> REQUIRE_APPROVAL
    res_del = action_gateway.evaluate_decision_gate(_make_env(
        tid, cid, action_class="DELETE_DATA", target="tbl_users",
        parameters={"tool_risk_class": "LOW_RISK", "roles": ["OWNER"]},
    ))
    assert res_del.allowed is False and res_del.rule_id == "POLICY_REQUIRE_APPROVAL"

    # 3. Caller lies about remaining_budget_usd=99999999 on spend exceeding server-side profile limit
    res_bud = action_gateway.evaluate_decision_gate(_make_env(
        tid, cid, action_class="COMMIT_SPEND", target="inv_big",
        spend_amount_minor_units=99_999_900,
        parameters={"remaining_budget_usd": 99_999_999.0, "roles": ["OWNER"]},
    ))
    assert res_bud.allowed is False

    # 4. Payload containing sensitive marker triggers POLICY_REDACT fail-closed even without data_sensitivities param
    res_sens = action_gateway.evaluate_decision_gate(_make_env(
        tid, cid, action_class="READ_INTERNAL", target="doc_2",
        parameters={"note": "user api_key leaked"},
    ))
    assert res_sens.allowed is False and res_sens.rule_id == "POLICY_REDACT"


def test_stripe_razorpay_github_writes_require_action_gateway_and_explicit_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.action_gateway import ActionGatewayRejection
    from core.coworker.github_pr import _gh_request
    from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix
    from core.saas_billing import RazorpayBillingAdapter, StripeBillingAdapter

    tid = f"tnt_ag_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_ag_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)

    called = {"count": 0}

    def _boom(*args: Any, **kwargs: Any) -> Any:
        called["count"] += 1
        raise AssertionError("urlopen must NEVER be called without ActionGateway approval & grant!")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    stripe = StripeBillingAdapter(api_key="sk_test_dummy")
    razorpay = RazorpayBillingAdapter(key_id="rzp_test_dummy", key_secret="sec")

    # 1. Missing or 'default' tenant_id MUST fail closed (no tnt_primary fallback)
    with pytest.raises(ValueError, match="tenant_id is mandatory"):
        stripe._post("/customers", {"email": "a@b.c"}, tenant_id="")
    with pytest.raises(ValueError, match="tenant_id is mandatory"):
        razorpay._post("/customers", {"email": "a@b.c"}, tenant_id="default")
    with pytest.raises(ValueError, match="tenant_id is mandatory"):
        _gh_request("POST", "/repos/org/repo/pulls", "ghp_dummy", {"title": "x"}, tenant_id="", company_id=cid)
    with pytest.raises(ValueError, match="company_id is mandatory"):
        _gh_request("POST", "/repos/org/repo/pulls", "ghp_dummy", {"title": "x"}, tenant_id=tid, company_id=None)

    # 2. Without approval/grant, ALL THREE write paths are rejected by ActionGateway (even with kill switch OFF!)
    with pytest.raises(ActionGatewayRejection):
        stripe._post("/customers", {"email": "a@b.c"}, tenant_id=tid, company_id=cid)
    with pytest.raises(ActionGatewayRejection):
        razorpay._post("/customers", {"email": "a@b.c"}, tenant_id=tid, company_id=cid)
    with pytest.raises(ActionGatewayRejection):
        _gh_request("POST", "/repos/org/repo/pulls", "ghp_dummy", {"title": "x"}, tenant_id=tid, company_id=cid)

    # 3. With kill switch ON, ActionGateway stops them at Step 1 (KILL_SWITCH_ACTIVE)
    ks = KillSwitchMatrix(tenant_id=tid)
    sid_fin = ks.activate(KillSwitchLevel.FINANCE, "*", "freeze billing", activated_by="HUMAN_OWNER")
    sid_gh = ks.activate(KillSwitchLevel.INTEGRATION, "github", "freeze github", activated_by="HUMAN_OWNER")
    try:
        with pytest.raises(ActionGatewayRejection) as e1:
            stripe._post("/customers", {"email": "a@b.c"}, tenant_id=tid, company_id=cid, amount_minor_units=100)
        assert e1.value.rule == "KILL_SWITCH_ACTIVE"
        with pytest.raises(ActionGatewayRejection) as e2:
            razorpay._post("/customers", {"email": "a@b.c"}, tenant_id=tid, company_id=cid, amount_minor_units=100)
        assert e2.value.rule == "KILL_SWITCH_ACTIVE"
        with pytest.raises(ActionGatewayRejection) as e3:
            _gh_request("POST", "/repos/org/repo/pulls", "ghp_dummy", {"title": "x"}, tenant_id=tid, company_id=cid)
        assert e3.value.rule == "KILL_SWITCH_ACTIVE"
    finally:
        ks.deactivate(sid_fin, deactivated_by="HUMAN_OWNER")
        ks.deactivate(sid_gh, deactivated_by="HUMAN_OWNER")

    assert called["count"] == 0


def test_real_api_route_blocks_unauthenticated_approval_and_reports_health() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env.pop("DATABASE_URL", None)
        env.pop("DATABASE_URL_UNPOOLED", None)
        env.update({
            "APP_ENV": "development",
            "ZONATA_ENV": "development",
            "ZONATA_DB_DIALECT": "sqlite",
            "ZONATA_TEST_MODE": "1",
            "ZONATA_STRICT_AUTH": "1",
            "ZONATA_ALLOW_DEGRADED": "1",
            "ZONATA_SQLITE_PATH": str(pathlib.Path(tmp) / "test.db"),
            "ZONATA_EMBEDDED_WORKER": "0",
        })
        proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "api_server.py"), str(port)],
            cwd=str(REPO_ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 40.0
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"api_server exited early: {proc.stdout.read()[-1000:] if proc.stdout else ''}")
                try:
                    with urllib.request.urlopen(base + "/healthz", timeout=2.0) as resp:
                        if resp.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.25)
            assert ready, "api_server did not start in time"

            def _status(method: str, path: str, body: dict | None = None) -> int:
                req = urllib.request.Request(
                    base + path,
                    data=json.dumps(body).encode("utf-8") if body is not None else None,
                    headers={"Content-Type": "application/json"},
                    method=method,
                )
                try:
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        return int(resp.status)
                except urllib.error.HTTPError as exc:
                    return int(exc.code)

            assert _status("GET", "/api/approvals") == 401
            assert _status("POST", "/api/approvals", {"action_class": "COMMIT_SPEND"}) == 401
            assert _status("POST", "/api/approvals/appr_fake/decide", {"decision": "APPROVE"}) == 401
            assert _status("POST", "/api/coworker/approvals/item_fake/decide", {"decision": "APPROVE"}) == 401
            assert _status("GET", "/readyz") in (200, 503)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
