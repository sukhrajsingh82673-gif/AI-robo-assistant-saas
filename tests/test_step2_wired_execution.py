"""Step 2 Part B PR 1: Real execution wiring tests for ActionGateway, grants, kill switches,
migrated billing/GitHub outbound paths, and real HTTP API route checks.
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
from typing import Any, Tuple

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


def test_action_gateway_enforces_grants_policy_and_new_killswitch_scopes() -> None:
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import action_gateway
    from core.authority.grants import AuthorityGateway
    from core.authority.types import PrincipalType
    from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix

    tid = f"tnt_w_{uuid.uuid4().hex[:8]}"
    other_tid = f"tnt_o_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_w_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)
    _seed_tenant_company(other_tid, f"cmp_o_{uuid.uuid4().hex[:8]}")

    gw = AuthorityGateway(persist=True)
    grant = gw.issue_grant(
        tenant_id=tid, identity_id="agt_1", operation="READ_INTERNAL",
        resource="report_q4", granted_by="owner_1", granted_by_type=PrincipalType.OWNER.value,
        ttl_seconds=120.0,
    )

    def _make_env(**kw: Any) -> ActionEnvelope:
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

    # 1. Valid persisted grant + clean policy -> ALLOWED
    env_ok = _make_env(
        intent="read q4 report", target="report_q4",
        parameters={"grant_id": grant.grant_id, "intent": "read q4 report"},
    )
    res = action_gateway.evaluate_decision_gate(env_ok)
    assert res.allowed is True, f"Expected ALLOWED, got {res.rule_id}: {res.reason}"

    # 2. Cross-tenant grant reuse -> DENIED
    env_xt = _make_env(
        tenant_id=other_tid, intent="read q4 report", target="report_q4",
        parameters={"grant_id": grant.grant_id},
    )
    res_xt = action_gateway.evaluate_decision_gate(env_xt)
    assert res_xt.allowed is False and res_xt.rule_id == "CROSS_TENANT_DENIED"

    # 3. Non-transferable grant -> DENIED
    env_nt = _make_env(
        agent_id="agt_2", principal_id="agt_2",
        intent="read q4 report", target="report_q4",
        parameters={"grant_id": grant.grant_id},
    )
    res_nt = action_gateway.evaluate_decision_gate(env_nt)
    assert res_nt.allowed is False and res_nt.rule_id == "GRANT_NON_TRANSFERABLE"

    # 4. Revoked persisted grant -> DENIED
    assert gw.revoke_grant(grant.grant_id, tenant_id=tid, revoked_by="owner_1", reason="rotated") is True
    res_rev = action_gateway.evaluate_decision_gate(env_ok)
    assert res_rev.allowed is False and res_rev.rule_id == "GRANT_REVOKED"

    # 5. PolicyEngineV2 blocks RESTRICTED data sent to external model
    env_dlp = _make_env(
        intent="summarize", target="doc_1",
        parameters={"data_classification": "RESTRICTED", "is_external_model": True, "model_id": "ext/free"},
    )
    res_dlp = action_gateway.evaluate_decision_gate(env_dlp)
    assert res_dlp.allowed is False and res_dlp.rule_id == "POLICY_DENY"

    # 6. PolicyEngineV2 puts new capability in SANDBOX_ONLY
    env_new = _make_env(
        intent="run_new", target="cap_x",
        parameters={"is_new_capability": True},
    )
    res_new = action_gateway.evaluate_decision_gate(env_new)
    assert res_new.allowed is False and res_new.rule_id == "POLICY_SANDBOX_ONLY"

    # 6a. PolicyEngineV2 REDACT decision fails closed instead of bypassing
    env_redact = _make_env(
        intent="forward", target="doc_2",
        parameters={"data_sensitivities": ["SSN"]},
    )
    res_redact = action_gateway.evaluate_decision_gate(env_redact)
    assert res_redact.allowed is False and res_redact.rule_id == "POLICY_REDACT"

    # 6b. Governed principals cannot self-assert OWNER/SECURITY_ADMIN via parameters
    env_spoof = _make_env(
        intent="read restricted", target="doc_hr",
        parameters={"data_classification": "HIGHLY_RESTRICTED", "roles": ["OWNER"]},
    )
    res_spoof = action_gateway.evaluate_decision_gate(env_spoof)
    assert res_spoof.allowed is False and res_spoof.rule_id == "POLICY_DENY"

    # 7. FINANCE kill switch halts spend action through ActionGateway
    ks = KillSwitchMatrix(tenant_id=tid)
    sid = ks.activate(KillSwitchLevel.FINANCE, "*", "freeze spend", activated_by="HUMAN_OWNER")
    try:
        env_fin = _make_env(
            action_class="COMMIT_SPEND", intent="pay", target="inv_1",
            spend_amount_minor_units=5000,
        )
        res_fin = action_gateway.evaluate_decision_gate(env_fin)
        assert res_fin.allowed is False and res_fin.rule_id == "KILL_SWITCH_ACTIVE"
    finally:
        ks.deactivate(sid, deactivated_by="HUMAN_OWNER")

    # 8. SESSION, EXECUTION, DOMAIN, and TOOL kill switches are enforced
    scope_cases = [
        ("SESSION", "sess_1", "session_id"),
        ("EXECUTION", "exec_1", "execution_id"),
        ("DOMAIN", "example.com", "domain"),
        ("TOOL", "tool_1", "tool_id"),
    ]
    for level_name, target_id, param_name in scope_cases:
        scope_sid = ks.activate(level_name, target_id, f"halt {level_name}", activated_by="HUMAN_OWNER")
        try:
            env_scope = _make_env(parameters={param_name: target_id})
            res_scope = action_gateway.evaluate_decision_gate(env_scope)
            assert res_scope.allowed is False and res_scope.rule_id == "KILL_SWITCH_ACTIVE", (
                f"{level_name} kill switch was not enforced"
            )
        finally:
            ks.deactivate(scope_sid, deactivated_by="HUMAN_OWNER")


def test_migrated_billing_and_github_paths_obey_killswitch_before_urlopen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.coworker.github_pr import _gh_request
    from core.killswitch_matrix import KillSwitchEngagedException, KillSwitchLevel, KillSwitchMatrix
    from core.saas_billing import RazorpayBillingAdapter, StripeBillingAdapter

    tid = f"tnt_ks_{uuid.uuid4().hex[:8]}"
    called = {"count": 0}

    def _boom(*args: Any, **kwargs: Any) -> Any:
        called["count"] += 1
        raise AssertionError("urlopen must NEVER be called when kill switch is engaged!")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    ks = KillSwitchMatrix(tenant_id=tid)
    sid_fin = ks.activate(KillSwitchLevel.FINANCE, "*", "freeze billing", activated_by="HUMAN_OWNER")
    sid_gh = ks.activate(KillSwitchLevel.INTEGRATION, "github", "freeze github", activated_by="HUMAN_OWNER")
    try:
        with pytest.raises(KillSwitchEngagedException):
            StripeBillingAdapter(api_key="sk_test_dummy")._post("/customers", {"email": "a@b.c"}, tenant_id=tid)
        with pytest.raises(KillSwitchEngagedException):
            RazorpayBillingAdapter(key_id="rzp_test_dummy", key_secret="sec")._post("/customers", {"email": "a@b.c"}, tenant_id=tid)
        with pytest.raises(KillSwitchEngagedException):
            _gh_request("POST", "/repos/org/repo/pulls", "ghp_dummy", {"title": "x"}, tenant_id=tid)

        stripe = StripeBillingAdapter(api_key="sk_test_dummy")
        razorpay = RazorpayBillingAdapter(key_id="rzp_test_dummy", key_secret="sec")
        assert stripe.create_customer(tid, "a@b.c")["success"] is False
        assert stripe.sync_metered_usage("si_1", 1, tenant_id=tid)["success"] is False
        assert razorpay.create_customer(tid, "a@b.c")["success"] is False
        assert razorpay.create_order(10.0, tid, "rcpt_1")["success"] is False
        assert called["count"] == 0
    finally:
        ks.deactivate(sid_fin, deactivated_by="HUMAN_OWNER")
        ks.deactivate(sid_gh, deactivated_by="HUMAN_OWNER")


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

            # Unauthenticated approval creation/decision MUST be rejected (401)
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
