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


def _start_inproc_server(monkeypatch: pytest.MonkeyPatch):
    """Start api_server.RoboAssistantRequestHandler on an ephemeral port with mocked external HTTP."""
    import hashlib
    import http.server
    import io
    import threading
    import urllib.parse

    import api_server
    import core.coworker.github_pr as gh_mod

    provider_calls: list[dict[str, Any]] = []
    real_urlopen = urllib.request.urlopen

    class _FakeResp:
        def __init__(self, body: dict[str, Any], status: int = 200) -> None:
            self._data = json.dumps(body).encode("utf-8")
            self.status = status

        def read(self, n: int = -1) -> bytes:
            return self._data if n < 0 else self._data[:n]

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: Any) -> bool:
            return False

    def _mock_urlopen(req: Any, *args: Any, **kwargs: Any) -> Any:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        parsed = urllib.parse.urlparse(url)
        if parsed.netloc in ("api.stripe.com", "api.razorpay.com", "api.github.com"):
            method = getattr(req, "get_method", lambda: "GET")()
            raw_body = req.data.decode("utf-8", "replace") if getattr(req, "data", None) else ""
            provider_calls.append({
                "host": parsed.netloc,
                "method": method,
                "path": parsed.path,
                "body": raw_body,
            })
            if parsed.netloc == "api.stripe.com":
                if parsed.path == "/v1/customers":
                    return _FakeResp({"id": "cus_mock_123", "email": "owner@example.com"})
                if parsed.path == "/v1/checkout/sessions":
                    return _FakeResp({"id": "cs_mock_456", "url": "https://checkout.stripe.mock/cs_mock_456"})
            if parsed.netloc == "api.razorpay.com":
                if parsed.path == "/v1/orders":
                    form = json.loads(raw_body or "{}")
                    return _FakeResp({
                        "id": "order_mock_789",
                        "amount": form.get("amount"),
                        "currency": form.get("currency", "INR"),
                        "status": "created",
                    })
            if parsed.netloc == "api.github.com":
                if method == "GET" and "/git/ref/heads/" in parsed.path:
                    return _FakeResp({"object": {"sha": "abc123def456"}})
                if method == "POST" and parsed.path.endswith("/git/refs"):
                    return _FakeResp({"ref": "refs/heads/feat/test"}, status=201)
                if method == "PUT" and "/contents/" in parsed.path:
                    return _FakeResp({"content": {"sha": "file_sha_1"}}, status=201)
                if method == "POST" and parsed.path.endswith("/pulls"):
                    return _FakeResp({"number": 42, "html_url": "https://github.mock/org/repo/pull/42"}, status=201)
            raise AssertionError(f"Unexpected mocked provider call: {method} {url}")
        return real_urlopen(req, *args, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", _mock_urlopen)
    # Non-mock-prefixed fake keys so adapters pass is_configured() without touching real providers
    monkeypatch.setattr(api_server.saas_billing_engine.stripe, "api_key", "sk_live_unit_stub_000")
    monkeypatch.setattr(api_server.saas_billing_engine.razorpay, "key_id", "rzp_live_unit_stub")
    monkeypatch.setattr(api_server.saas_billing_engine.razorpay, "key_secret", "sec_unit_stub")
    monkeypatch.setattr(gh_mod, "_resolve_github_token", lambda tid, cid: "ghp_unit_stub_token")
    monkeypatch.setenv("ZONATA_PUBLIC_GA_MODE", "1")
    monkeypatch.setenv("ZONATA_RESTRICTED_PILOT_MODE", "0")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), api_server.RoboAssistantRequestHandler)
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    def _http(method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict[str, Any]]:
        hdrs = {"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            base + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers=hdrs,
            method=method,
        )
        try:
            with real_urlopen(req, timeout=30.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            return int(exc.code), json.loads(exc.read().decode("utf-8") or "{}")

    return srv, base, _http, provider_calls


def _seed_owner_and_agent(tid: str, cid: str) -> tuple[str, str, str, str]:
    from core.auth import UserManager, UserRole

    _seed_tenant_company(tid, cid)
    owner = UserManager.create_user_with_credentials(
        tenant_id=tid,
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        name="Owner",
        password="StrongPassword!123",
        role=UserRole.OWNER,
        company_id=cid,
        principal_type="HUMAN",
        email_verified=1,
    )
    owner_uid = owner["user_id"]
    agent_uid = f"agt_wrk_{uuid.uuid4().hex[:8]}"
    owner_tok = UserManager.generate_token({
        "user_id": owner_uid, "tenant_id": tid, "company_id": cid,
        "role": UserRole.OWNER, "principal_type": "HUMAN", "permissions": ["*"],
    })
    agent_tok = UserManager.generate_token({
        "user_id": agent_uid, "tenant_id": tid, "company_id": cid,
        "role": "AGENT", "principal_type": "AGENT", "permissions": ["*"],
    })
    return owner_uid, owner_tok, agent_uid, agent_tok


def test_real_routes_customer_checkout_and_agent_approval_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end real-route test with ZERO direct DB inserts for tenant/owner/approval/grant.

    Uses real POST /api/auth/register, POST /api/approvals, POST /api/approvals/<id>/decide
    (which issues a short-lived single-use grant), POST /api/billing/checkout, and
    POST /api/coworker/nodes/github/pr. External providers are mocked over urllib only.
    """
    import hashlib
    from core.auth import UserManager
    from core.authority.budget_guard import spend_budget_guard

    srv, base, _http, calls = _start_inproc_server(monkeypatch)
    try:
        # Register brand-new customer + tenant + company via REAL signup route (no DB inserts!)
        email = f"owner_{uuid.uuid4().hex[:8]}@example.com"
        st, reg = _http("POST", "/api/auth/register", {
            "email": email, "password": "StrongPassword!123",
            "name": "Ada Owner", "company_name": "Acme Real Route Co",
        })
        assert st in (200, 201), f"Register failed ({st}): {reg}"
        owner_tok = reg.get("token") or reg.get("access_token")
        assert owner_tok, reg
        owner_user = reg.get("user") or {}
        tid = owner_user.get("tenant_id") or reg.get("tenant_id")
        cid = owner_user.get("company_id") or reg.get("company_id")
        owner_uid = owner_user.get("user_id")
        assert tid and cid and owner_uid, reg

        agent_uid = f"agt_wrk_{uuid.uuid4().hex[:8]}"
        agent_tok = UserManager.generate_token({
            "user_id": agent_uid, "tenant_id": tid, "company_id": cid,
            "role": "AGENT", "principal_type": "AGENT", "permissions": ["*"],
        })

        # CASE 1: Logged-in human OWNER customer pays on Stripe & Razorpay across ALL paid tiers.
        # First Stripe call creates & stores customer_id; subsequent Stripe calls reuse it (never recreating or trusting browser).
        for idx, tier in enumerate(("STARTER", "PRO", "ENTERPRISE")):
            calls.clear()
            st, data = _http("POST", "/api/billing/checkout", {"provider": "stripe", "tier": tier}, token=owner_tok)
            assert st == 200, f"Human OWNER Stripe {tier} failed ({st}): {data}"
            assert data["success"] is True and data["checkout_session_id"] == "cs_mock_456"
            if idx == 0:
                assert [(c["host"], c["path"]) for c in calls] == [
                    ("api.stripe.com", "/v1/customers"),
                    ("api.stripe.com", "/v1/checkout/sessions"),
                ]
            else:
                assert [(c["host"], c["path"]) for c in calls] == [
                    ("api.stripe.com", "/v1/checkout/sessions"),
                ]

            calls.clear()
            st, data = _http("POST", "/api/billing/checkout", {"provider": "razorpay", "tier": tier}, token=owner_tok)
            assert st == 200, f"Human OWNER Razorpay {tier} failed ({st}): {data}"
            assert data["success"] is True and data["order_id"] == "order_mock_789"
            assert [(c["host"], c["path"]) for c in calls] == [("api.razorpay.com", "/v1/orders")]

        # Item 3: Browser trying to override customer_id is REJECTED (403, 0 Stripe calls)
        calls.clear()
        st, d_spoof = _http(
            "POST", "/api/billing/checkout",
            {"provider": "stripe", "tier": "STARTER", "customer_id": "cus_victim_other_tenant"},
            token=owner_tok,
        )
        assert st == 403 and d_spoof.get("code") == "CUSTOMER_ID_OVERRIDE_FORBIDDEN", (st, d_spoof)
        assert calls == []

        # CASE 2: AI Agent MUST be blocked without approval + grant (0 provider calls)
        calls.clear()
        st, d_stripe = _http(
            "POST", "/api/billing/checkout",
            {"provider": "stripe", "tier": "STARTER"},
            token=agent_tok,
        )
        assert st == 403 and str(d_stripe.get("code", "")).startswith("GATEWAY_DENIED"), (st, d_stripe)
        assert calls == []

        st, d_rzp = _http(
            "POST", "/api/billing/checkout",
            {"provider": "razorpay", "tier": "STARTER"},
            token=agent_tok,
        )
        assert st == 403 and str(d_rzp.get("code", "")).startswith("GATEWAY_DENIED"), (st, d_rzp)
        assert calls == []

        gh_files = [{"path": "docs/note.md", "content": "hello world\n"}]
        st, d_gh = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/agent-pr", "base_branch": "main",
                "title": "Add note", "body": "Automated change", "files": gh_files,
            },
            token=agent_tok,
        )
        assert st == 403 and str(d_gh.get("code", "")).startswith("GATEWAY_DENIED"), (st, d_gh)
        assert calls == []

        # Fund tenant operating budget via authority guard for AI agent spend checks
        spend_budget_guard.set_budget(tid, cid, "OPERATING", 10_000)  # $100.00

        # 2a. Stripe checkout through REAL unified approval API (no DB inserts for approval/grant!)
        stripe_payload = {
            "mode": "subscription",
            "customer": "cus_mock_123",
            "success_url": f"{base}/?billing=success",
            "cancel_url": f"{base}/?billing=cancelled",
            "line_items[0][quantity]": 1,
            "line_items[0][price_data][currency]": "usd",
            "line_items[0][price_data][unit_amount]": 4900,
            "line_items[0][price_data][product_data][name]": "ZONATA Starter plan",
            "line_items[0][price_data][recurring][interval]": "month",
            "metadata[tenant_id]": tid,
        }
        st, appr_s = _http("POST", "/api/approvals", {
            "action_class": "COMMIT_SPEND",
            "resource": "stripe:/checkout/sessions",
            "payload": stripe_payload,
            "approver_role": "OWNER",
        }, token=agent_tok)
        assert st == 201 and appr_s.get("approval_id", "").startswith("appr_"), (st, appr_s)

        # Agent trying to approve its own request MUST fail (403)
        st, bad_dec = _http("POST", f"/api/approvals/{appr_s['approval_id']}/decide", {
            "decision": "APPROVE",
        }, token=agent_tok)
        assert st == 403, (st, bad_dec)

        # Owner sees pending governed approval via GET /api/approvals and approves -> gets short-lived grant_id!
        st, lst = _http("GET", "/api/approvals", token=owner_tok)
        assert st == 200 and any(a["approval_id"] == appr_s["approval_id"] for a in lst.get("governed", [])), (st, lst)
        st, dec_s = _http("POST", f"/api/approvals/{appr_s['approval_id']}/decide", {
            "decision": "APPROVE",
            "grant_ttl_seconds": 300,
        }, token=owner_tok)
        assert st == 200 and dec_s.get("status") == "APPROVED" and dec_s.get("grant_id", "").startswith("grt_"), (st, dec_s)

        calls.clear()
        st, d_s_ok = _http(
            "POST", "/api/billing/checkout",
            {
                "provider": "stripe", "tier": "STARTER",
                "approval_id": appr_s["approval_id"], "grant_id": dec_s["grant_id"],
            },
            token=agent_tok,
        )
        assert st == 200, f"Approved agent Stripe failed ({st}): {d_s_ok}"
        assert [(c["host"], c["path"]) for c in calls] == [("api.stripe.com", "/v1/checkout/sessions")]

        # Item 1: Budget MUST be reduced ($100.00 - $49.00 = $51.00 remaining)
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 5100) is True
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 5101) is False

        # Item 1: Replaying the exact same approval & grant MUST fail (APPROVAL_ALREADY_USED / GRANT_ALREADY_USED)
        calls.clear()
        st, d_replay = _http(
            "POST", "/api/billing/checkout",
            {
                "provider": "stripe", "tier": "STARTER",
                "approval_id": appr_s["approval_id"], "grant_id": dec_s["grant_id"],
            },
            token=agent_tok,
        )
        assert st == 403 and "ALREADY_USED" in str(d_replay.get("code", "")), (st, d_replay)
        assert calls == []

        # 2b. GitHub PR through REAL unified approval API -> USED status after single execution
        gh_payload = {
            "repo": "acme/demo", "branch": "feat/agent-pr", "base_branch": "main",
            "title": "Add note", "body": "Automated change",
            "files": [{"path": "docs/note.md", "sha256": hashlib.sha256(b"hello world\n").hexdigest()}],
        }
        st, appr_g = _http("POST", "/api/approvals", {
            "action_class": "EXTERNAL_API_WRITE",
            "resource": "github:pr:acme/demo:feat/agent-pr",
            "payload": gh_payload,
            "approver_role": "OWNER",
        }, token=agent_tok)
        assert st == 201, (st, appr_g)
        st, dec_g = _http("POST", f"/api/approvals/{appr_g['approval_id']}/decide", {
            "decision": "APPROVE",
        }, token=owner_tok)
        assert st == 200 and dec_g.get("grant_id", "").startswith("grt_"), (st, dec_g)

        calls.clear()
        st, d_g_ok = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/agent-pr", "base_branch": "main",
                "title": "Add note", "body": "Automated change", "files": gh_files,
                "approval_id": appr_g["approval_id"], "grant_id": dec_g["grant_id"],
            },
            token=agent_tok,
        )
        assert st == 201 and d_g_ok.get("pr_number") == 42, f"Approved agent GitHub PR failed ({st}): {d_g_ok}"
        assert [(c["method"], c["path"]) for c in calls] == [
            ("GET", "/repos/acme/demo/git/ref/heads/main"),
            ("POST", "/repos/acme/demo/git/refs"),
            ("PUT", "/repos/acme/demo/contents/docs/note.md"),
            ("POST", "/repos/acme/demo/pulls"),
        ]

        # Approval status is now USED (visible in GET /api/approvals history)
        st, lst2 = _http("GET", "/api/approvals", token=owner_tok)
        used_item = next(a for a in lst2["governed"] if a["approval_id"] == appr_g["approval_id"])
        assert used_item["status"] == "USED" and used_item["used_at"] is not None

        # Replaying GitHub PR approval & grant MUST fail with 0 calls
        calls.clear()
        st, d_g_replay = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/agent-pr", "base_branch": "main",
                "title": "Add note", "body": "Automated change", "files": gh_files,
                "approval_id": appr_g["approval_id"], "grant_id": dec_g["grant_id"],
            },
            token=agent_tok,
        )
        assert st == 403 and "ALREADY_USED" in str(d_g_replay.get("code", "")), (st, d_g_replay)
        assert calls == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_parallel_10_requests_never_double_pay_or_double_pr(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 1: 10 parallel requests with the SAME approval_id + grant_id -> EXACTLY 1 executes, 9 denied."""
    import concurrent.futures
    import hashlib
    from core.auth import UserManager
    from core.authority.budget_guard import spend_budget_guard

    srv, base, _http, calls = _start_inproc_server(monkeypatch)
    try:
        st, reg = _http("POST", "/api/auth/register", {
            "email": f"race_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Race Owner", "company_name": "Race Test Co",
        })
        assert st in (200, 201), (st, reg)
        owner_tok = reg["token"]
        tid = reg["user"]["tenant_id"]
        cid = reg["user"]["company_id"]
        agent_uid = f"agt_race_{uuid.uuid4().hex[:8]}"
        agent_tok = UserManager.generate_token({
            "user_id": agent_uid, "tenant_id": tid, "company_id": cid,
            "role": "AGENT", "principal_type": "AGENT", "permissions": ["*"],
        })
        spend_budget_guard.set_budget(tid, cid, "OPERATING", 50_000)  # $500

        # A. 10 parallel Razorpay orders with one $49 approval + grant
        rzp_payload = {
            "amount": 416500, "currency": "INR",
            "receipt": f"rcpt_{tid}"[:40], "notes": {"tenant_id": tid},
        }
        st, appr_r = _http("POST", "/api/approvals", {
            "action_class": "COMMIT_SPEND", "resource": "razorpay:/orders",
            "payload": rzp_payload, "approver_role": "OWNER",
        }, token=agent_tok)
        assert st == 201, (st, appr_r)
        st, dec_r = _http("POST", f"/api/approvals/{appr_r['approval_id']}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st == 200 and dec_r.get("grant_id"), (st, dec_r)

        calls.clear()
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            futs = [
                ex.submit(_http, "POST", "/api/billing/checkout", {
                    "provider": "razorpay", "tier": "STARTER",
                    "approval_id": appr_r["approval_id"], "grant_id": dec_r["grant_id"],
                }, agent_tok)
                for _ in range(10)
            ]
            results = [f.result() for f in futs]

        ok_codes = [s for s, _ in results if s == 200]
        denied_codes = [s for s, _ in results if s == 403]
        assert len(ok_codes) == 1, f"Expected exactly 1 Razorpay success, got {results}"
        assert len(denied_codes) == 9, f"Expected 9 denials, got {results}"
        assert len([c for c in calls if c["host"] == "api.razorpay.com" and c["path"] == "/v1/orders"]) == 1
        # Budget reduced by EXACTLY $49.00 (4900 cents): $451.00 left
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 45100) is True
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 45101) is False

        # B. 10 parallel GitHub PR requests with one approval + grant
        gh_files = [{"path": "docs/race.md", "content": "once\n"}]
        gh_payload = {
            "repo": "acme/demo", "branch": "feat/race-pr", "base_branch": "main",
            "title": "Race PR", "body": "Only once",
            "files": [{"path": "docs/race.md", "sha256": hashlib.sha256(b"once\n").hexdigest()}],
        }
        st, appr_g = _http("POST", "/api/approvals", {
            "action_class": "EXTERNAL_API_WRITE",
            "resource": "github:pr:acme/demo:feat/race-pr",
            "payload": gh_payload, "approver_role": "OWNER",
        }, token=agent_tok)
        assert st == 201, (st, appr_g)
        st, dec_g = _http("POST", f"/api/approvals/{appr_g['approval_id']}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st == 200 and dec_g.get("grant_id"), (st, dec_g)

        calls.clear()
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            futs = [
                ex.submit(_http, "POST", "/api/coworker/nodes/github/pr", {
                    "repo": "acme/demo", "branch": "feat/race-pr", "base_branch": "main",
                    "title": "Race PR", "body": "Only once", "files": gh_files,
                    "approval_id": appr_g["approval_id"], "grant_id": dec_g["grant_id"],
                }, agent_tok)
                for _ in range(10)
            ]
            pr_results = [f.result() for f in futs]

        assert len([s for s, _ in pr_results if s == 201]) == 1, pr_results
        assert len([s for s, _ in pr_results if s == 403]) == 9, pr_results
        assert len([c for c in calls if c["host"] == "api.github.com" and c["path"].endswith("/pulls")]) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_owner_only_billing_and_g1_does_not_widen_ai_or_staff_rights(monkeypatch: pytest.MonkeyPatch) -> None:
    """Items 4 & 5: Non-OWNER humans see clear OWNER_ONLY_BILLING (not BUDGET_EXHAUSTED); G1 never widens AI/staff."""
    from core.action_gateway import action_gateway
    from core.auth import UserManager
    from core.authority.budget_guard import spend_budget_guard

    srv, base, _http, calls = _start_inproc_server(monkeypatch)
    try:
        st, reg = _http("POST", "/api/auth/register", {
            "email": f"g1_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "G1 Owner", "company_name": "G1 Co",
        })
        assert st in (200, 201), (st, reg)
        owner_uid = reg["user"]["user_id"]
        tid = reg["user"]["tenant_id"]
        cid = reg["user"]["company_id"]
        spend_budget_guard.set_budget(tid, cid, "OPERATING", 500_000)

        # Item 4: Non-OWNER humans (ADMIN, EXECUTIVE, USER) get clear OWNER_ONLY_BILLING message, NEVER BUDGET_EXHAUSTED
        for staff_role in ("ADMIN", "EXECUTIVE", "USER", "VIEWER"):
            staff = UserManager.create_user_with_credentials(
                tenant_id=tid,
                email=f"{staff_role.lower()}_{uuid.uuid4().hex[:6]}@example.com",
                name=staff_role, password="StrongPassword!123",
                role=staff_role, company_id=cid, principal_type="HUMAN", email_verified=1,
            )
            staff_tok = UserManager.generate_token({
                "user_id": staff["user_id"], "tenant_id": tid, "company_id": cid,
                "role": staff_role, "principal_type": "HUMAN", "permissions": [],
            })
            for provider in ("stripe", "razorpay"):
                calls.clear()
                st, d = _http("POST", "/api/billing/checkout", {"provider": provider, "tier": "STARTER"}, token=staff_tok)
                assert st == 403, (staff_role, provider, st, d)
                assert d.get("code") == "OWNER_ONLY_BILLING", (staff_role, provider, d)
                assert "BUDGET_EXHAUSTED" not in str(d), d
                assert "Owner" in str(d.get("error", "")), d
                assert calls == []

            # Item 5: Non-OWNER staff still capped at G9 ($100 single limit) in ActionGateway — NOT G1!
            res_staff_spend = action_gateway.evaluate_decision_gate(_make_env(
                tid, cid, agent_id=staff["user_id"], principal_id=staff["user_id"],
                principal_type="HUMAN", action_class="COMMIT_SPEND", target="vendor:inv_1",
                spend_amount_minor_units=19900,  # $199 > G9 $100
            ))
            assert res_staff_spend.allowed is False and res_staff_spend.rule_id == "AUTHORITY_LIMIT_EXCEEDED", res_staff_spend

        # Item 5: AI/Agent/Model remain capped at G9 AND require grant even if passing owner's user_id!
        for ptype in ("AGENT", "AI_EMPLOYEE", "MODEL"):
            res_ai = action_gateway.evaluate_decision_gate(_make_env(
                tid, cid, agent_id=owner_uid, principal_id=owner_uid,
                principal_type=ptype, action_class="COMMIT_SPEND", target="stripe:/checkout/sessions",
                workflow_id="saas_billing", spend_amount_minor_units=19900,
            ))
            assert res_ai.allowed is False and res_ai.rule_id == "AUTHORITY_LIMIT_EXCEEDED", (ptype, res_ai)
    finally:
        srv.shutdown()
        srv.server_close()


def test_adversarial_self_break_on_real_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    from core.authority.approvals import approvals_manager
    from core.authority.budget_guard import spend_budget_guard
    from core.authority.grants import authority_gateway
    from core.authority.types import PrincipalType
    from core.db import db
    from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix

    srv, base, _http, calls = _start_inproc_server(monkeypatch)
    try:
        tid = f"tnt_adv_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_adv_{uuid.uuid4().hex[:8]}"
        tid2 = f"tnt_adv2_{uuid.uuid4().hex[:8]}"
        cid2 = f"cmp_adv2_{uuid.uuid4().hex[:8]}"
        owner_uid, owner_tok, agent_uid, agent_tok = _seed_owner_and_agent(tid, cid)
        owner2_uid, owner2_tok, agent2_uid, agent2_tok = _seed_owner_and_agent(tid2, cid2)
        spend_budget_guard.set_budget(tid, cid, "OPERATING", 500_000)
        spend_budget_guard.set_budget(tid2, cid2, "OPERATING", 500_000)

        # 1. Spoofing principal_type="OWNER" / role="OWNER" in JSON body MUST NOT bypass gate
        calls.clear()
        st, d = _http(
            "POST", "/api/billing/checkout",
            {"provider": "razorpay", "tier": "STARTER", "principal_type": "OWNER", "role": "OWNER"},
            token=agent_tok,
        )
        assert st == 403 and calls == [], (st, d, calls)
        st, d = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/spoof", "title": "t", "body": "b",
                "files": [], "principal_type": "OWNER", "role": "OWNER",
            },
            token=agent_tok,
        )
        assert st == 403 and calls == [], (st, d, calls)

        # 2. INTEGRATION kill switch derived from envelope.target MUST still block Stripe, Razorpay, GitHub
        ks = KillSwitchMatrix(tenant_id=tid)
        for integ, req_path, body, tok in (
            ("stripe", "/api/billing/checkout", {"provider": "stripe", "tier": "STARTER"}, owner_tok),
            ("razorpay", "/api/billing/checkout", {"provider": "razorpay", "tier": "STARTER"}, owner_tok),
            ("github", "/api/coworker/nodes/github/pr", {"repo": "acme/demo", "branch": "feat/ks", "title": "t", "body": "b", "files": []}, owner_tok),
        ):
            sid = ks.activate(KillSwitchLevel.INTEGRATION, integ, f"block {integ}", activated_by="HUMAN_OWNER")
            try:
                calls.clear()
                st, d = _http("POST", req_path, body, token=tok)
                assert st == 403 and "KILL_SWITCH_ACTIVE" in str(d.get("code", "")), (integ, st, d)
                assert calls == [], (integ, calls)
            finally:
                ks.deactivate(sid, deactivated_by="HUMAN_OWNER")

        # 3. Prepare valid GitHub approval & grant, then try to tamper file content, cross-tenant, and revoke
        gh_payload = {
            "repo": "acme/demo", "branch": "feat/tamper", "base_branch": "main",
            "title": "Safe", "body": "Safe",
            "files": [{"path": "README.md", "sha256": hashlib.sha256(b"safe\n").hexdigest()}],
        }
        appr_g = approvals_manager.create_approval_request(
            tid, cid, "act_gt", "EXTERNAL_API_WRITE", gh_payload, agent_uid, agent_uid, approver_role="OWNER"
        )
        approvals_manager.approve(appr_g["approval_id"], tid, cid, owner_uid, PrincipalType.OWNER.value, "OWNER")
        grt_g = authority_gateway.issue_grant(
            tenant_id=tid, identity_id=agent_uid, operation="EXTERNAL_API_WRITE",
            resource="github:pr:acme/demo:feat/tamper", granted_by=owner_uid,
            granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
        )
        # 3a. Tampered file content -> APPROVAL_PAYLOAD_MISMATCH (0 GitHub calls!)
        calls.clear()
        st, d = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/tamper", "base_branch": "main",
                "title": "Safe", "body": "Safe",
                "files": [{"path": "README.md", "content": "EVIL BACKDOOR\n"}],
                "approval_id": appr_g["approval_id"], "grant_id": grt_g.grant_id,
            },
            token=agent_tok,
        )
        assert st == 403 and "APPROVAL_PAYLOAD_MISMATCH" in str(d.get("code", "")), (st, d)
        assert calls == []

        # 3b. Cross-tenant replay -> 403 (0 GitHub calls!)
        st, d = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/tamper", "base_branch": "main",
                "title": "Safe", "body": "Safe",
                "files": [{"path": "README.md", "content": "safe\n"}],
                "approval_id": appr_g["approval_id"], "grant_id": grt_g.grant_id,
            },
            token=agent2_tok,
        )
        assert st == 403 and calls == [], (st, d)

        # 3c. Revoked grant -> 403 (0 GitHub calls!)
        authority_gateway.revoke_grant(grt_g.grant_id, tenant_id=tid, revoked_by=owner_uid, reason="revoked")
        st, d = _http(
            "POST", "/api/coworker/nodes/github/pr",
            {
                "repo": "acme/demo", "branch": "feat/tamper", "base_branch": "main",
                "title": "Safe", "body": "Safe",
                "files": [{"path": "README.md", "content": "safe\n"}],
                "approval_id": appr_g["approval_id"], "grant_id": grt_g.grant_id,
            },
            token=agent_tok,
        )
        assert st == 403 and "GRANT_REVOKED" in str(d.get("code", "")), (st, d)
        assert calls == []

        # 4. Expired approval + altered tier on Razorpay -> 403 (0 calls!)
        rzp_starter = {"amount": 416500, "currency": "INR", "receipt": f"rcpt_{tid}"[:40], "notes": {"tenant_id": tid}}
        appr_exp = approvals_manager.create_approval_request(
            tid, cid, "act_rexp", "COMMIT_SPEND", rzp_starter, agent_uid, agent_uid,
            approver_role="OWNER", expires_in_seconds=-5.0,
        )
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE action_approvals SET status='APPROVED', approver_id=?, approver_type='OWNER' WHERE approval_id=?",
                (owner_uid, appr_exp["approval_id"]),
            )
            conn.commit()
        grt_r = authority_gateway.issue_grant(
            tenant_id=tid, identity_id=agent_uid, operation="COMMIT_SPEND",
            resource="razorpay:/orders", granted_by=owner_uid,
            granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
        )
        st, d = _http(
            "POST", "/api/billing/checkout",
            {"provider": "razorpay", "tier": "STARTER", "approval_id": appr_exp["approval_id"], "grant_id": grt_r.grant_id},
            token=agent_tok,
        )
        assert st == 403 and "APPROVAL_EXPIRED" in str(d.get("code", "")), (st, d)
        assert calls == []

        # Altered tier (STARTER approved -> PRO requested)
        appr_ok = approvals_manager.create_approval_request(
            tid, cid, "act_rpro", "COMMIT_SPEND", rzp_starter, agent_uid, agent_uid, approver_role="OWNER"
        )
        approvals_manager.approve(appr_ok["approval_id"], tid, cid, owner_uid, PrincipalType.OWNER.value, "OWNER")
        st, d = _http(
            "POST", "/api/billing/checkout",
            {"provider": "razorpay", "tier": "PRO", "approval_id": appr_ok["approval_id"], "grant_id": grt_r.grant_id},
            token=agent_tok,
        )
        assert st == 403 and "APPROVAL_PAYLOAD_MISMATCH" in str(d.get("code", "")), (st, d)
        assert calls == []

        # 5. Stripe without stored customer_id and only ONE approval fails closed at create_customer (0 calls!)
        st, d = _http(
            "POST", "/api/billing/checkout",
            {"provider": "stripe", "tier": "STARTER", "approval_id": appr_ok["approval_id"], "grant_id": grt_r.grant_id},
            token=agent_tok,
        )
        assert st == 403 and calls == [], (st, d)
    finally:
        srv.shutdown()
        srv.server_close()
