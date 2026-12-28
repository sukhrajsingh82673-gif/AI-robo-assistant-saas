"""PHASE A verification tests: server-side data class, honest pricing,
pre-call budget stop, gated legacy adapters, and direct model HTTP CI guard.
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
from unittest.mock import patch

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(base: str, method: str, path: str, body=None, token=None, timeout: float = 20.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"raw": raw}


def test_unknown_data_class_defaults_confidential_ignores_global_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown company data class = CONFIDENTIAL even when global env says TEST."""
    from core.db import db
    from core.llm.policy import tenant_model_policy
    from core.ports.base import PortStatus
    from core.ports.llm import DataPolicyViolationError, ModelTier, llm_gateway

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-dc-"))
    db_file = tmpdir / "dc.db"
    monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
    monkeypatch.setenv("ZONATA_DB_PATH", str(db_file))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ZONATA_TEST_MODE", "0")
    # Attacker / stale global env var tries to mark ALL tenants TEST:
    monkeypatch.setenv("ZONATA_TENANT_DATA_CLASS", "TEST")
    monkeypatch.setenv("GEMINI_API_KEY", "fake_gem_key_for_dc_test_0123456789")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake_or_key_for_dc_test_0123456789")
    monkeypatch.setenv("ZONATA_LLM_TIER_WORKER", "google:gemini-3.5-flash-lite,openrouter:meta-llama/llama-3.3-70b-instruct:free")
    db._init_db()

    tid = f"tnt_dc_{uuid.uuid4().hex[:6]}"
    cid_unknown = f"cmp_unk_{uuid.uuid4().hex[:6]}"
    cid_test = f"cmp_tst_{uuid.uuid4().hex[:6]}"
    now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'DC Co', ?)", (tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Unmarked Co', 'SaaS', 'NEW', ?)", (cid_unknown, tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Explicit Test Co', 'SaaS', 'NEW', ?)", (cid_test, tid, now))
        # Explicitly mark ONLY cid_test as TEST in server-side settings_values
        conn.execute(
            """INSERT INTO settings_values
               (tenant_id, company_id, scope_type, scope_id, setting_key, value_json, locked, version, updated_by, updated_at)
               VALUES (?, ?, 'company', ?, 'ai_tenant_data_class', '"TEST"', 0, 1, 'owner', ?)""",
            (tid, cid_test, cid_test, now),
        )
        conn.commit()

    tenant_model_policy.set_policy(tenant_id=tid, company_id=cid_unknown, allowed_providers=["google", "openrouter", "ollama"])
    tenant_model_policy.set_policy(tenant_id=tid, company_id=cid_test, allowed_providers=["google", "openrouter", "ollama"])

    assert llm_gateway.resolve_company_data_class(tid, cid_unknown) == "CONFIDENTIAL"
    assert llm_gateway.resolve_company_data_class(tid, cid_test) == "TEST"
    # Unknown company MUST block primary AND fallback!
    with patch.object(llm_gateway, "dispatch_http_completion") as m_http:
        with pytest.raises(DataPolicyViolationError, match="DATA_CLASS_POLICY_BLOCKED"):
            llm_gateway.generate(tenant_id=tid, company_id=cid_unknown, tier=ModelTier.WORKER, prompt="Confidential Q4")
        assert m_http.call_count == 0

    # Explicit TEST company IS allowed!
    with patch.object(llm_gateway, "dispatch_http_completion", return_value=("ok test", {"prompt_tokens": 5, "completion_tokens": 2})) as m_ok:
        res = llm_gateway.generate(tenant_id=tid, company_id=cid_test, tier=ModelTier.WORKER, prompt="Synthetic hello")
    assert m_ok.call_count == 1 and res.status == PortStatus.OK


def test_cost_zero_only_when_free_tier_configured_and_unknown_conservative(monkeypatch: pytest.MonkeyPatch) -> None:
    """Price 0 ONLY when provider is explicitly configured as free tier; unknown uses (3000, 15000)."""
    from core.ports.llm import llm_gateway

    monkeypatch.delenv("ZONATA_FREE_TIER_PROVIDERS", raising=False)
    # Without explicit free-tier configuration, NOTHING external is priced at 0!
    assert llm_gateway.calculate_cost_micro_usd("gemini-3.5-flash-lite", 1000, 1000, provider="google") == 18000
    assert llm_gateway.calculate_cost_micro_usd("meta-llama/llama-3.3-70b-instruct:free", 1000, 1000, provider="openrouter") == 18000
    assert llm_gateway.calculate_cost_micro_usd("brand-new-unknown-model", 1000, 1000, provider="openai") == 18000
    # Local Ollama IS genuinely $0
    assert llm_gateway.calculate_cost_micro_usd("llama3.2", 1000, 1000, provider="ollama") == 0

    # Explicitly configure free-tier providers
    monkeypatch.setenv("ZONATA_FREE_TIER_PROVIDERS", "google,openrouter")
    assert llm_gateway.calculate_cost_micro_usd("gemini-3.5-flash-lite", 1000, 1000, provider="google") == 0
    assert llm_gateway.calculate_cost_micro_usd("meta-llama/llama-3.3-70b-instruct:free", 1000, 1000, provider="openrouter") == 0
    # Non-:free OpenRouter slug is STILL charged conservatively even when openrouter is in free list!
    assert llm_gateway.calculate_cost_micro_usd("openai/gpt-4o", 1000, 1000, provider="openrouter") == 18000
    assert llm_gateway.calculate_cost_micro_usd("claude-sonnet-4-5", 1000, 1000, provider="anthropic") == 18000


def test_over_budget_mission_stops_before_http_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """When a mission exceeds budget, llm_gateway stops strictly BEFORE making the HTTP call."""
    from core.db import db
    from core.llm.budget import BudgetExhaustionError, llm_budget_manager
    from core.ports.llm import ModelTier, llm_gateway

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-prebud-"))
    monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
    monkeypatch.setenv("ZONATA_DB_PATH", str(tmpdir / "prebud.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ZONATA_TEST_MODE", "0")
    monkeypatch.delenv("ZONATA_FREE_TIER_PROVIDERS", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fake_gem_key_for_budget_test_0123456789")
    monkeypatch.setenv("ZONATA_LLM_TIER_WORKER", "google:gemini-3.5-flash-lite")
    db._init_db()

    tid = f"tnt_pb_{uuid.uuid4().hex[:6]}"
    cid = f"cmp_{tid}"
    mid = f"msn_{uuid.uuid4().hex[:6]}"
    now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'Bud Co', ?)", (tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Bud Co', 'SaaS', 'NEW', ?)", (cid, tid, now))
        conn.execute(
            """INSERT INTO settings_values
               (tenant_id, company_id, scope_type, scope_id, setting_key, value_json, locked, version, updated_by, updated_at)
               VALUES (?, ?, 'company', ?, 'ai_tenant_data_class', '"TEST"', 0, 1, 'owner', ?)""",
            (tid, cid, cid, now),
        )
        conn.commit()

    # Cap mission at 100 micro-USD (< worst-case conservative reservation for max_tokens=200 -> 3000 micro-USD)
    llm_budget_manager.set_budget(tenant_id=tid, company_id=cid, entity_type="MISSION", entity_id=mid, allocated_micro_usd=100, caller_principal_type="OWNER")
    with patch.object(llm_gateway, "dispatch_http_completion") as m_http:
        with pytest.raises(BudgetExhaustionError):
            llm_gateway.generate(tenant_id=tid, company_id=cid, tier=ModelTier.WORKER, mission_id=mid, prompt="Hello", max_tokens=200)
        assert m_http.call_count == 0, "HTTP call fired despite insufficient mission budget!"


def test_real_app_routes_block_spoofed_data_class_and_gate_neon_ai() -> None:
    """Through real HTTP app routes:
    1. Attacker sends data_class='TEST' in POST /api/missions/durable for unmarked company -> 403 DATA_CLASS_POLICY_BLOCKED, 0 HTTP calls.
    2. POST /api/v1/neon/ai/chat enforces company data class (403 for unmarked company, 0 HTTP calls).
    3. Direct neon_ai_gateway.chat_completion() without tenant/company fails closed.
    """
    from core.auth import UserManager
    from core.neon_ai_gateway import neon_ai_gateway

    # Direct call without tenant_id/company_id fails closed
    os.environ["NEON_AI_GATEWAY_BASE_URL"] = "https://gateway.neon.test"
    os.environ["NEON_AI_GATEWAY_TOKEN"] = "fake_neon_tok_0123456789"
    try:
        missing = neon_ai_gateway.chat_completion([{"role": "user", "content": "hi"}])
        assert not missing["success"] and missing.get("code") == "MISSING_TENANT_CONTEXT", missing
    finally:
        os.environ.pop("NEON_AI_GATEWAY_BASE_URL", None)
        os.environ.pop("NEON_AI_GATEWAY_TOKEN", None)

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-pa-http-"))
    db_file = tmpdir / "pa.db"
    http_calls_log = tmpdir / "http_calls.log"
    secret = "test_secret_phase_a_0123456789abcdef"
    env = dict(os.environ, **{
        "ZONATA_TEST_MODE": "0",
        "APP_ENV": "staging",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_DB_DIALECT": "sqlite",
        "ZONATA_DB_PATH": str(db_file),
        "ZONATA_SESSION_TEST_DB": str(db_file),
        "ZONATA_TENANT_DATA_CLASS": "TEST",  # global env attack — MUST be ignored!
        "GEMINI_API_KEY": "fake_gem_key_for_http_test_0123456789",
        "ZONATA_LLM_TIER_WORKER": "google:gemini-3.5-flash-lite",
        "NEON_AI_GATEWAY_BASE_URL": "https://gateway.neon.test",
        "NEON_AI_GATEWAY_TOKEN": "fake_neon_tok_0123456789",
        "ZONATA_HTTP_CALLS_LOG": str(http_calls_log),
    })
    env.pop("DATABASE_URL", None)
    env.pop("ZONATA_FREE_TIER_PROVIDERS", None)

    boot = r"""
import os, sys, pathlib, http.server
sys.path.insert(0, os.environ["ZONATA_REPO_ROOT"])
from core.db import db
from core.ports.llm import llm_gateway
log_p = pathlib.Path(os.environ["ZONATA_HTTP_CALLS_LOG"])
def _spy_dispatch(**kw):
    with log_p.open("a", encoding="utf-8") as fh:
        fh.write(f"{kw.get('provider')}:{kw.get('model')}\n")
    return "SPY_OK", {"prompt_tokens": 5, "completion_tokens": 2}
llm_gateway.dispatch_http_completion = _spy_dispatch
db._init_db()
import api_server
srv = http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), api_server.RoboAssistantRequestHandler)
srv.serve_forever()
"""
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    p = subprocess.Popen([sys.executable, "-c", boot], env=dict(env, PORT=str(port)), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        dl = time.time() + 15.0
        while time.time() < dl:
            try:
                _http(base, "GET", "/healthz", timeout=1.0)
                break
            except Exception:
                time.sleep(0.2)

        st, reg = _http(base, "POST", "/api/auth/register", {
            "email": f"pa_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": "Confidential Co",
        })
        assert st == 201, (st, reg)
        tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
        old_s = os.environ.get("ZONATA_AUTH_SECRET")
        os.environ["ZONATA_AUTH_SECRET"] = secret
        try:
            agent_tok = UserManager.generate_token({
                "user_id": f"agt_pa_{uuid.uuid4().hex[:6]}",
                "tenant_id": tid, "company_id": cid, "role": "AGENT", "principal_type": "AGENT", "permissions": ["*"],
            })
            admin_tok = UserManager.generate_token({
                "user_id": f"adm_pa_{uuid.uuid4().hex[:6]}",
                "tenant_id": tid, "company_id": cid, "role": "GLOBAL_ADMIN", "principal_type": "HUMAN", "permissions": ["*"],
            })
        finally:
            if old_s is None:
                os.environ.pop("ZONATA_AUTH_SECRET", None)
            else:
                os.environ["ZONATA_AUTH_SECRET"] = old_s

        # 1. Request tries to spoof data_class='TEST' on an unmarked (CONFIDENTIAL) company!
        st_m, body_m = _http(base, "POST", "/api/missions/durable", {
            "objective": "Spoofed test class",
            "to": ["x@y.test"],
            "subject": "Attack",
            "data_class": "TEST",
            "ai_tenant_data_class": "TEST",
        }, token=agent_tok)
        assert st_m == 403 and body_m.get("code") == "DATA_CLASS_POLICY_BLOCKED", (st_m, body_m)
        assert not http_calls_log.exists(), "External model was called for CONFIDENTIAL company!"

        # 2. /api/v1/neon/ai/chat as GLOBAL_ADMIN on unmarked (CONFIDENTIAL) company -> 403 DATA_CLASS_POLICY_BLOCKED!
        st_n, body_n = _http(base, "POST", "/api/v1/neon/ai/chat", {
            "messages": [{"role": "user", "content": "secret financial plan"}],
            "model": "gpt-5-mini",
        }, token=admin_tok)
        assert st_n == 403 and body_n.get("code") == "DATA_CLASS_POLICY_BLOCKED", (st_n, body_n)
        assert not http_calls_log.exists(), "Neon AI Gateway leaked CONFIDENTIAL company data!"
    finally:
        p.terminate()
        try:
            p.wait(timeout=5.0)
        except Exception:
            p.kill()


def test_hermes_and_local_adapters_blocked_in_prod_and_routed(monkeypatch: pytest.MonkeyPatch) -> None:
    """hermes_adapter and hermes_agent_v3 are blocked in prod; local_inference_adapter routes via llm_gateway."""
    from core.coworker.adapters.hermes_adapter import HermesComputerUseAdapter
    from core.coworker.hermes_agent_v3 import HermesInferenceGateway
    from core.coworker.local_inference_adapter import LocalInferenceAdapter, LocalInferenceStatus
    from core.ports.llm import llm_gateway

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("ZONATA_ALLOW_LEGACY_HERMES_ADAPTER", raising=False)

    ha = HermesComputerUseAdapter(endpoint="https://hermes.example.test", api_key="fake_key")
    with patch.object(llm_gateway, "dispatch_http_completion") as m_h:
        r1 = ha.call_hermes_inference([{"role": "user", "content": "hi"}])
    assert r1["status"] == "BLOCKED_IN_PRODUCTION" and m_h.call_count == 0

    hg = HermesInferenceGateway(endpoint="https://hermes.example.test", api_key="fake_key")
    with patch.object(llm_gateway, "dispatch_http_completion") as m_h2:
        r2 = hg.generate_completion([{"role": "user", "content": "hi"}])
    assert r2["status"] == "BLOCKED_IN_PRODUCTION" and m_h2.call_count == 0

    la = LocalInferenceAdapter(tenant_id="tnt_local", company_id="cmp_local")
    fake_health = LocalInferenceStatus(
        available=True, endpoint="http://127.0.0.1:11434", provider="ollama",
        active_model="llama3.2", ram_usage_mb=100, hardware_constrained=False,
        status="ONLINE", error=None, is_language_model=True, engine_kind="LLM",
    )
    with patch.object(la, "inspect_inference_health", return_value=fake_health), \
         patch.object(llm_gateway, "dispatch_http_completion", return_value=("local ok", {"prompt_tokens": 4, "completion_tokens": 2})) as m_loc:
        r3 = la.dispatch_hermes_reasoning([{"role": "user", "content": "hello"}])
    assert r3["status"] == "COMPLETED" and m_loc.call_count == 1


def test_ci_direct_model_call_guard_catches_new_bypass() -> None:
    """scripts/check_direct_model_calls.py passes on repo and catches any new direct completion call."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_dmc", REPO_ROOT / "scripts" / "check_direct_model_calls.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.scan_repo(REPO_ROOT) == []

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="zonata-dmc-"))
    bad = tmp / "core" / "bad_adapter.py"
    bad.parent.mkdir(parents=True)
    bad.write_text(
        'import urllib.request\nurl = "https://api.openai.com/v1/chat/completions"\nurllib.request.urlopen(url)\n',
        encoding="utf-8",
    )
    hits = mod.scan_repo(tmp)
    assert len(hits) == 1 and hits[0][0] == "core/bad_adapter.py", hits


def test_review_fixes_approvals_grants_and_killswitch_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression tests for Round-1 adversarial review findings #1, #2, #6, #7, #9."""
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway
    from core.authority.approvals import approvals_manager
    from core.authority.grants import authority_gateway
    from core.db import db
    from core.distributed_coordination import coordination
    from core.killswitch_matrix import KillSwitchMatrix

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-rf1-"))
    monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
    monkeypatch.setenv("ZONATA_DB_PATH", str(tmpdir / "rf1.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ZONATA_TEST_MODE", "0")
    db._init_db()

    tid_a = f"tnt_a_{uuid.uuid4().hex[:6]}"
    tid_b = f"tnt_b_{uuid.uuid4().hex[:6]}"
    cid_a, cid_b = f"cmp_{tid_a}", f"cmp_{tid_b}"
    now = time.time()
    with db.get_connection() as conn:
        for tid, cid in ((tid_a, cid_a), (tid_b, cid_b)):
            conn.execute("INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'Co', ?)", (tid, now))
            conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Co', 'SaaS', 'NEW', ?)", (cid, tid, now))
        conn.commit()

    # #2: ALL governed principal types (case-normalized) blocked from approving requests & issuing grants
    from core.authority.approvals import AIApprovalError
    from core.authority.grants import Rule15Violation

    req_a = approvals_manager.create_approval_request(
        tenant_id=tid_a, company_id=cid_a, action_id=f"act_req_{uuid.uuid4().hex[:6]}",
        action_class="SEND_EXTERNAL", payload={"to": "a@b.c"},
        requester_id="agt_1", maker_id="agt_1", approver_role="OWNER", resource="email:x",
    )
    aid = req_a["approval_id"]
    for bad_ptype in ("AI_EMPLOYEE", "agent", "SUBAGENT", "SERVICE", "WORKER", "CONNECTOR"):
        with pytest.raises(AIApprovalError):
            approvals_manager.approve(
                approval_id=aid, tenant_id=tid_a, company_id=cid_a,
                approver_id="bot_1", approver_type=bad_ptype, approver_role="OWNER",
            )
        with pytest.raises(Rule15Violation):
            authority_gateway.issue_grant(
                tenant_id=tid_a, identity_id="agt_1",
                operation="SEND_EXTERNAL", resource="email:*",
                granted_by="bot_1", granted_by_type=bad_ptype,
            )

    # #1: Re-approving an already APPROVED request is rejected
    approvals_manager.approve(
        approval_id=aid, tenant_id=tid_a, company_id=cid_a,
        approver_id="own_1", approver_type="OWNER", approver_role="OWNER",
    )
    with pytest.raises(ValueError, match="already 'APPROVED'"):
        approvals_manager.approve(
            approval_id=aid, tenant_id=tid_a, company_id=cid_a,
            approver_id="own_2", approver_type="OWNER", approver_role="OWNER",
        )

    # #9: Nested handoff fails closed with PERMISSION_STATE_UNAVAILABLE if is_action_off lookup raises
    outer_env = ActionEnvelope(
        action_id=f"act_out_{uuid.uuid4().hex[:6]}", tenant_id=tid_b, company_id=cid_b,
        mission_id="m_nest", workflow_id="w_nest", agent_id="own_b", parent_agent_id=None,
        capability_id="", target="email:nest@test", intent="send", parameters_hash="",
        risk_class="LOW", authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=f"ik_nest_{uuid.uuid4().hex[:6]}",
        deadline=now + 60, parent_action_id=None, causality_id="c_nest",
        created_at=now, expires_at=now + 60, parameters={},
        action_class="READ_INTERNAL", principal_type="OWNER", principal_id="own_b",
    )
    inner_env = ActionEnvelope(
        action_id=f"act_in_{uuid.uuid4().hex[:6]}", tenant_id=tid_b, company_id=cid_b,
        mission_id="m_nest", workflow_id="w_nest", agent_id="own_b", parent_agent_id=None,
        capability_id="", target="email:nest@test", intent="send", parameters_hash="",
        risk_class="LOW", authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=outer_env.idempotency_key,
        deadline=now + 60, parent_action_id=outer_env.action_id, causality_id="c_nest",
        created_at=now, expires_at=now + 60, parameters={},
        action_class="READ_INTERNAL", principal_type="OWNER", principal_id="own_b",
    )
    def _outer_exec():
        with patch("core.authority.autonomy_ladder_v2.action_autonomy_registry.is_action_off", side_effect=RuntimeError("db down")):
            return action_gateway.execute_governed_operation(inner_env, lambda: "should_not_run")
    with pytest.raises(ActionGatewayRejection) as nest_exc:
        action_gateway.execute_governed_operation(outer_env, _outer_exec)
    assert nest_exc.value.rule == "PERMISSION_STATE_UNAVAILABLE"

    # #7: KillSwitchMatrix switch_id has no 8-char prefix collision and scopes FINANCE by tenant
    ks_a = KillSwitchMatrix(tenant_id=tid_a)
    ks_b = KillSwitchMatrix(tenant_id=tid_b)
    sw1 = ks_a.activate("AGENT", "agt_same_111", "r1")
    sw2 = ks_a.activate("AGENT", "agt_same_222", "r2")
    assert sw1 != sw2
    ks_a.activate("FINANCE", tid_a, "tenant A finance halt")
    assert ks_a.is_activated("FINANCE", tid_a)
    assert not ks_b.deactivate("FINANCE", tid_a), "Tenant B must not deactivate Tenant A kill switch!"
    assert ks_a.is_activated("FINANCE", tid_a)

    # ActionGateway blocks Tenant A finance action, allows checking Tenant B unaffected by Tenant A FINANCE switch
    env_a = ActionEnvelope(
        action_id=f"act_a_{uuid.uuid4().hex[:6]}", tenant_id=tid_a, company_id=cid_a,
        mission_id="m1", workflow_id="w1", agent_id="agt_x", parent_agent_id=None,
        capability_id="", target="stripe:/v1/charges", intent="pay", parameters_hash="",
        risk_class="HIGH", authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=f"ik_a_{uuid.uuid4().hex[:6]}",
        deadline=now + 60, parent_action_id=None, causality_id="c1",
        created_at=now, expires_at=now + 60, parameters={"amount_minor_units": 100},
        action_class="COMMIT_SPEND", principal_type="AGENT", principal_id="agt_x",
        spend_amount_minor_units=100,
    )
    assert action_gateway._check_kill_switches(env_a) is not None
    env_b = ActionEnvelope(
        action_id=f"act_b_{uuid.uuid4().hex[:6]}", tenant_id=tid_b, company_id=cid_b,
        mission_id="m2", workflow_id="w2", agent_id="agt_y", parent_agent_id=None,
        capability_id="", target="stripe:/v1/charges", intent="pay", parameters_hash="",
        risk_class="HIGH", authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=f"ik_b_{uuid.uuid4().hex[:6]}",
        deadline=now + 60, parent_action_id=None, causality_id="c2",
        created_at=now, expires_at=now + 60, parameters={"amount_minor_units": 100},
        action_class="COMMIT_SPEND", principal_type="AGENT", principal_id="agt_y",
        spend_amount_minor_units=100,
    )
    assert action_gateway._check_kill_switches(env_b) is None

    # #6: Pre-execution budget failure releases idempotency key instead of locking for 24h
    ik_rel = f"ik_rel_{uuid.uuid4().hex[:6]}"
    env_bud = ActionEnvelope(
        action_id=f"act_rel_{uuid.uuid4().hex[:6]}", tenant_id=tid_b, company_id=cid_b,
        mission_id="m_rel", workflow_id="w_rel", agent_id="own_b", parent_agent_id=None,
        capability_id="", target="vendor:charge", intent="charge", parameters_hash="",
        risk_class="HIGH", authorization_contract_id=None, approval_id=None,
        credential_handle=None, idempotency_key=ik_rel,
        deadline=now + 60, parent_action_id=None, causality_id="c3",
        created_at=now, expires_at=now + 60, parameters={"amount_minor_units": 5000},
        action_class="COMMIT_SPEND", principal_type="OWNER", principal_id="own_b",
        spend_amount_minor_units=5000,
    )
    with patch("core.action_gateway.spend_budget_guard.reserve", return_value=False):
        with pytest.raises(ActionGatewayRejection) as exc_info:
            action_gateway.execute_governed_operation(env_bud, lambda: {"ok": True})
    assert exc_info.value.rule == "BUDGET_EXHAUSTED"
    assert coordination.get_idempotency_key(f"{tid_b}:{ik_rel}") is None


def test_review_fixes_billing_idempotency_and_model_ssrf_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression tests for Round-1 adversarial review findings #4, #5, #10, #11, #12, #13, #19."""
    from core.coworker.hermes_agent_v3 import HermesInferenceGateway
    from core.db import db
    from core.llm.openrouter_facts import PROVIDER_CONFIDENTIALITY_DEFAULTS
    from core.ports.llm import DataPolicyViolationError, llm_gateway
    from core.saas_billing import RazorpayBillingAdapter, SaasBillingEngine, StripeBillingAdapter
    from core.settings.presets import is_paid_model

    # #10: openai_compatible defaults NON_CONFIDENTIAL & is_paid_model fails closed
    assert PROVIDER_CONFIDENTIALITY_DEFAULTS["openai_compatible"]["confidentiality_tier"] == "NON_CONFIDENTIAL"
    assert PROVIDER_CONFIDENTIALITY_DEFAULTS["openai_compatible"]["allows_real_data"] is False
    assert is_paid_model("openai", "gpt-5-mini") is True
    assert is_paid_model("openai", "gpt-4.1") is True
    assert is_paid_model("anthropic", "claude-sonnet-4-5") is True
    assert is_paid_model("unknown_vendor", "mystery-model-x") is True
    assert is_paid_model("openrouter", "meta-llama/llama-3.3-70b-instruct:free") is False
    assert is_paid_model("ollama", "llama3.2") is False

    # #11: public IP on "ollama" blocked for CONFIDENTIAL data
    assert llm_gateway._is_verified_local_endpoint("http://127.0.0.1:11434") is True
    assert llm_gateway._is_verified_local_endpoint("http://8.8.8.8:11434") is False
    with pytest.raises(DataPolicyViolationError, match="loopback/private"):
        llm_gateway.enforce_data_class_firewall(
            tenant_id="tnt_loc", company_id="cmp_loc",
            provider="ollama", model="llama3.2",
            data_class="CONFIDENTIAL", base_url="http://8.8.8.8:11434",
        )

    # #13: hermes_agent_v3 surfaces DataPolicyViolationError instead of swallowing
    monkeypatch.setenv("APP_ENV", "development")
    hg = HermesInferenceGateway(endpoint="https://hermes.example.test", api_key="fake")
    with patch.object(llm_gateway, "resolve_company_data_class", return_value="CONFIDENTIAL"), \
         patch.object(llm_gateway, "dispatch_http_completion") as m_hg:
        res_hg = hg.generate_completion([{"role": "user", "content": "secret"}])
    assert res_hg["status"] == "DATA_CLASS_POLICY_BLOCKED" and m_hg.call_count == 0

    # #19: Gemini API key passed via x-goog-api-key header, NOT ?key= query string
    captured_reqs = []

    class _FakeResp:
        headers = {}
        def read(self):
            return json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {}}).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=30.0):
        captured_reqs.append(req)
        return _FakeResp()

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        llm_gateway.dispatch_http_completion(
            provider="google", model="gemini-3.5-flash-lite",
            messages=[{"role": "user", "content": "hi"}],
            api_key="fake_gem_hdr_key",
        )
    assert captured_reqs and "key=" not in captured_reqs[0].full_url
    assert captured_reqs[0].get_header("X-goog-api-key") == "fake_gem_hdr_key"

    # #4: Stripe & Razorpay send deterministic Idempotency-Key headers
    seen_hdrs = []

    def _capture_ag(env, fn):
        seen_hdrs.append((env.target, env.idempotency_key))
        return {"id": "ok"}

    sa = StripeBillingAdapter(api_key="sk_live_fake_0123456789")
    ra = RazorpayBillingAdapter(key_id="rzp_live_fake", key_secret="rzp_sec_fake")
    with patch("core.action_gateway.action_gateway.execute_governed_operation", side_effect=_capture_ag):
        sa._post("/v1/customers", {"email": "a@b.c"}, tenant_id="tnt_bill", principal_type="OWNER", principal_id="own_1")
        sa._post("/v1/customers", {"email": "a@b.c"}, tenant_id="tnt_bill", principal_type="OWNER", principal_id="own_1")
        ra._post("/v1/customers", {"email": "a@b.c"}, tenant_id="tnt_bill", principal_type="OWNER", principal_id="own_1")
        ra._post("/v1/customers", {"email": "a@b.c"}, tenant_id="tnt_bill", principal_type="OWNER", principal_id="own_1")
    assert seen_hdrs[0][1] == seen_hdrs[1][1] and seen_hdrs[0][1].startswith("stripe-")
    assert seen_hdrs[2][1] == seen_hdrs[3][1] and seen_hdrs[2][1].startswith("rzp-")

    # #5: Persistent DB webhook dedup survives cleared in-memory set
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-wh-"))
    monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
    monkeypatch.setenv("ZONATA_DB_PATH", str(tmpdir / "wh.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db._init_db()
    eng = SaasBillingEngine()
    ev_id = f"ev_persist_{uuid.uuid4().hex[:8]}"
    assert eng._log_webhook_event(ev_id, "stripe", "invoice.payment_succeeded", {"id": ev_id}) is True
    eng._processed_webhook_events.clear()
    assert eng._log_webhook_event(ev_id, "stripe", "invoice.payment_succeeded", {"id": ev_id}) is False

