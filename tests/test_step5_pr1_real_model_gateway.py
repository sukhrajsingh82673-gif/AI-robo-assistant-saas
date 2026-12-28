"""PR #98 (Step 5 PR 1): Real AI Model Gateway Wiring & Policy Tests.

Covers:
1. Single routing authority: zero direct model HTTP calls outside ``core/ports/llm.py``.
2. ``NOT_CONFIGURED`` (never stub/fake success) when no provider API key is set.
3. OpenRouter ``:free`` guard and ``ZONATA_MODEL_COST_MODE=free_only`` block paid models.
4. Confidential/REAL data firewall blocks free/public providers (including fallback!).
5. ``_resolve_tier_config()`` auto-selects configured env API keys.
6. ``core/llm/live_probe.py`` routes strictly through ``llm_gateway.dispatch_http_completion``.
7. Per-mission LLM budget enforcement & cost/token recording through real app routes.
"""

from __future__ import annotations

import inspect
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


_ALL_KEY_ENVS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "XAI_API_KEY",
    "GROQ_API_KEY",
    "ZONATA_OPENAI_COMPAT_BASE_URL",
    "OLLAMA_BASE_URL",
    "VLLM_BASE_URL",
    "LLAMACPP_BASE_URL",
    "LOCAL_LLM_BASE_URL",
    "ZONATA_LLM_TIER_PLANNER",
    "ZONATA_LLM_TIER_WORKER",
    "ZONATA_LLM_TIER_FAST",
    "ZONATA_LLM_TIER_VISION",
    "ZONATA_LLM_TIER_EMBEDDING",
    "ZONATA_PREFER_DISCOVERED_MODELS",
)


def _clean_env(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    for k in _ALL_KEY_ENVS:
        monkeypatch.delenv(k, raising=False)
    for k, v in overrides.items():
        monkeypatch.setenv(k, v)


def test_no_direct_model_http_outside_llm_gateway() -> None:
    """Legacy helpers in llm_runtime and live_probe must delegate to llm_gateway."""
    import core.llm.live_probe as live_probe_mod
    from core.llm_runtime import LLMRuntime

    src_gem = inspect.getsource(LLMRuntime._call_gemini)
    src_ant = inspect.getsource(LLMRuntime._call_anthropic)
    src_probe = inspect.getsource(live_probe_mod._http_infer)

    for label, src in (("llm_runtime._call_gemini", src_gem), ("llm_runtime._call_anthropic", src_ant), ("live_probe._http_infer", src_probe)):
        assert "llm_gateway.dispatch_http_completion" in src, f"{label} bypasses llm_gateway"
        assert "urllib.request.urlopen" not in src, f"{label} makes direct HTTP call"
        assert "api.anthropic.com" not in src and "generativelanguage.googleapis.com" not in src, f"{label} hardcodes provider URL"


def test_not_configured_when_no_keys_outside_test_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no API keys and ZONATA_TEST_MODE=0, generate() returns NOT_CONFIGURED (never stub)."""
    from core.ports.base import PortStatus
    from core.ports.llm import ModelTier, llm_gateway

    _clean_env(monkeypatch, ZONATA_TEST_MODE="0", APP_ENV="staging")
    res = llm_gateway.generate(
        tenant_id=f"tnt_nc_{uuid.uuid4().hex[:6]}",
        company_id="cmp_nc",
        tier=ModelTier.WORKER,
        prompt="Draft a welcome note.",
    )
    assert res.status == PortStatus.NOT_CONFIGURED, res
    assert res.provider == "not_configured"
    assert res.text == ""
    assert res.sandbox is False
    assert "NOT_CONFIGURED" in (res.error or "")


def test_resolve_tier_config_auto_selects_configured_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Auto-detects configured provider keys and respects ZONATA_MODEL_COST_MODE=free_only."""
    from core.ports.llm import ModelTier, llm_gateway

    _clean_env(monkeypatch, GEMINI_API_KEY="fake_gem_key_for_unit_test_0123456789")
    assert llm_gateway._resolve_tier_config(ModelTier.WORKER)[0] == ("google", "gemini-3.5-flash-lite")

    _clean_env(monkeypatch, OPENROUTER_API_KEY="fake_or_key_for_unit_test_0123456789")
    or_p, or_m = llm_gateway._resolve_tier_config(ModelTier.WORKER)[0]
    assert or_p == "openrouter" and ":free" in or_m, (or_p, or_m)

    # free_only must NOT select paid-only Anthropic/OpenAI even when keys are present
    _clean_env(
        monkeypatch,
        ZONATA_MODEL_COST_MODE="free_only",
        ANTHROPIC_API_KEY="sk-ant-fake-0123456789",
        OPENAI_API_KEY="sk-fake-0123456789",
        GEMINI_API_KEY="fake_gem_key_for_unit_test_0123456789",
    )
    chain = llm_gateway._resolve_tier_config(ModelTier.WORKER)
    assert all(p not in ("anthropic", "openai", "xai") for p, _ in chain), chain
    assert chain[0][0] == "google"


def test_openrouter_free_guard_and_free_only_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """free_only blocks non-:free OpenRouter slugs and paid models; allows :free at $0 cost."""
    from core.llm.policy import tenant_model_policy
    from core.ports.base import PortStatus
    from core.ports.llm import DataPolicyViolationError, ModelTier, llm_gateway

    tid = f"tnt_free_{uuid.uuid4().hex[:6]}"
    cid = f"cmp_{tid}"
    tenant_model_policy.set_policy(
        tenant_id=tid,
        company_id=cid,
        allowed_providers=["openrouter", "anthropic", "google", "ollama", "sandbox"],
    )
    from core.db import db
    _now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'Free Guard Test', ?)", (tid, _now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Free Guard Test', 'SaaS', 'NEW', ?)", (cid, tid, _now))
        conn.execute(
            """INSERT INTO settings_values
               (tenant_id, company_id, scope_type, scope_id, setting_key, value_json, locked, version, updated_by, updated_at)
               VALUES (?, ?, 'company', ?, 'ai_tenant_data_class', '"TEST"', 0, 1, 'owner', ?)""",
            (tid, cid, cid, _now),
        )
        conn.commit()

    # 1. Paid OpenRouter slug blocked
    _clean_env(
        monkeypatch,
        ZONATA_TEST_MODE="0",
        ZONATA_MODEL_COST_MODE="free_only",
        OPENROUTER_API_KEY="fake_or_key_0123456789abcdef",
        ZONATA_LLM_TIER_WORKER="openrouter:openai/gpt-4o",
    )
    with pytest.raises(DataPolicyViolationError, match="FREE_ONLY_POLICY_BLOCKED"):
        llm_gateway.generate(tenant_id=tid, company_id=cid, tier=ModelTier.WORKER, prompt="hello")

    # 2. Paid Anthropic model blocked
    _clean_env(
        monkeypatch,
        ZONATA_TEST_MODE="0",
        ZONATA_MODEL_COST_MODE="free_only",
        ANTHROPIC_API_KEY="sk-ant-fake-0123456789abcdef",
        ZONATA_LLM_TIER_WORKER="anthropic:claude-sonnet-4-5",
    )
    with pytest.raises(DataPolicyViolationError, match="FREE_ONLY_POLICY_BLOCKED"):
        llm_gateway.generate(tenant_id=tid, company_id=cid, tier=ModelTier.WORKER, prompt="hello")

    # 3. :free OpenRouter slug permitted at 0 micro-USD ONLY when company is explicitly TEST
    # and provider is explicitly configured as free tier (isolated DB, mocked HTTP)
    from core.db import db
    tmp_or = pathlib.Path(tempfile.mkdtemp(prefix="zonata-orfree-"))
    monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
    monkeypatch.setenv("ZONATA_DB_PATH", str(tmp_or / "orfree.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db._init_db()
    now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'OR Free Test', ?) ON CONFLICT DO NOTHING", (tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'OR Free Test', 'SaaS', 'NEW', ?) ON CONFLICT DO NOTHING", (cid, tid, now))
        conn.execute(
            """INSERT INTO settings_values
               (tenant_id, company_id, scope_type, scope_id, setting_key, value_json, locked, version, updated_by, updated_at)
               VALUES (?, ?, 'company', ?, 'ai_tenant_data_class', '"TEST"', 0, 1, 'owner', ?) ON CONFLICT DO NOTHING""",
            (tid, cid, cid, now),
        )
        conn.commit()
    tenant_model_policy.set_policy(
        tenant_id=tid,
        company_id=cid,
        allowed_providers=["openrouter", "anthropic", "google", "ollama", "sandbox"],
    )
    _clean_env(
        monkeypatch,
        ZONATA_TEST_MODE="0",
        ZONATA_MODEL_COST_MODE="free_only",
        ZONATA_FREE_TIER_PROVIDERS="openrouter",
        OPENROUTER_API_KEY="fake_or_key_0123456789abcdef",
        ZONATA_LLM_TIER_WORKER="openrouter:meta-llama/llama-3.3-70b-instruct:free",
    )
    with patch.object(llm_gateway, "dispatch_http_completion", return_value=("Free-tier OK", {"prompt_tokens": 12, "completion_tokens": 5})) as mock_disp:
        res = llm_gateway.generate(tenant_id=tid, company_id=cid, tier=ModelTier.WORKER, prompt="hi")
    assert mock_disp.called
    assert res.status == PortStatus.OK
    assert res.cost_micro_usd == 0
    assert res.text == "Free-tier OK"


def test_confidential_data_firewall_blocks_free_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """CONFIDENTIAL and REAL data classes block free/public models — including on fallback!"""
    from core.ports.llm import DataPolicyViolationError, ModelTier, llm_gateway

    tid = f"tnt_fw_{uuid.uuid4().hex[:6]}"
    cid = f"cmp_{tid}"

    for dc in ("CONFIDENTIAL", "REAL"):
        _clean_env(
            monkeypatch,
            ZONATA_TEST_MODE="0",
            ZONATA_TENANT_DATA_CLASS=dc,
            GEMINI_API_KEY="fake_gem_key_0123456789abcdef",
            OPENROUTER_API_KEY="fake_or_key_0123456789abcdef",
            ZONATA_LLM_TIER_WORKER="google:gemini-2.5-flash,openrouter:meta-llama/llama-3.3-70b-instruct:free",
        )
        with patch.object(llm_gateway, "dispatch_http_completion") as mock_disp:
            with pytest.raises(DataPolicyViolationError, match="DATA_CLASS_POLICY_BLOCKED"):
                llm_gateway.generate(tenant_id=tid, company_id=cid, tier=ModelTier.WORKER, prompt="Secret payroll")
            assert not mock_disp.called, f"Firewall failed to block {dc} data from external free model!"


def test_live_probe_routes_through_llm_gateway_and_sanitizes() -> None:
    """run_live_probe() invokes llm_gateway.dispatch_http_completion and never leaks keys."""
    from core.llm.live_probe import run_live_probe
    from core.ports.llm import llm_gateway

    fake_secret = "AIzaSySecretKeyNeverLeak987654"
    with patch.object(llm_gateway, "dispatch_http_completion", return_value=("pong", {"prompt_tokens": 5, "completion_tokens": 1})) as m_ok:
        res_ok = run_live_probe(provider="google", model="gemini-2.5-flash", env={"GEMINI_API_KEY": fake_secret})
    assert m_ok.called and res_ok["status"] == "VERIFIED", res_ok
    assert fake_secret not in json.dumps(res_ok)

    with patch.object(llm_gateway, "dispatch_http_completion", side_effect=RuntimeError(f"bad key {fake_secret}")):
        res_err = run_live_probe(provider="google", model="gemini-2.5-flash", env={"GEMINI_API_KEY": fake_secret})
    assert res_err["status"] == "FAILED"
    assert fake_secret not in json.dumps(res_err) and "[REDACTED]" in res_err["detail"]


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


def test_mission_records_llm_usage_and_enforces_per_mission_budget() -> None:
    """Real app HTTP routes: mission records token/cost usage AND enforces budget ceiling."""
    from core.auth import UserManager

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-llm-budget-"))
    db_file = tmpdir / "llm_budget.db"
    sink = tmpdir / "sent.jsonl"
    secret = "test_secret_llm_budget_0123456789abcdef"
    env = dict(os.environ, **{
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_DB_DIALECT": "sqlite",
        "ZONATA_DB_PATH": str(db_file),
        "ZONATA_SESSION_TEST_DB": str(db_file),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
    })
    env.pop("DATABASE_URL", None)

    boot = r"""
import json, os, sys, uuid, pathlib, http.server
sys.path.insert(0, os.environ["ZONATA_REPO_ROOT"])
from core.db import db
from core.ports.base import PortStatus, ProviderResult
from core.ports.llm import LLMGenerationResult, llm_gateway
from core.llm.budget import llm_budget_manager
import core.tools.builtins.email_tools as email_tools_mod

sink_path = pathlib.Path(os.environ["ZONATA_MOCK_EMAIL_SINK"])
class _MockEmail:
    def send(self, to, subject, body, from_addr=None, idempotency_key=None, **kw):
        mid = f"<cost-{uuid.uuid4().hex[:8]}@zonata.test>"
        with sink_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"to": list(to), "subject": subject, "body": body, "message_id": mid}) + "\n")
        return ProviderResult(status=PortStatus.ACCEPTED_BY_PROVIDER, provider="mock_email", provider_ref=mid, sandbox=True)

email_tools_mod.resolve_email_provider = lambda: _MockEmail()
_orig_gen = llm_gateway.generate
def _costed_gen(tenant_id, company_id, tier, prompt, mission_id=None, **kw):
    # Enforce real llm_budget_manager reservation (25,000 micro-USD per call = 2.5 cents)
    chain = [("TENANT", tenant_id), ("COMPANY", company_id)]
    if mission_id:
        chain.append(("MISSION", mission_id))
    rid = llm_budget_manager.reserve(
        tenant_id=tenant_id, company_id=company_id, entity_chain=chain,
        max_cost_micro_usd=25000, mission_id=mission_id,
    )
    llm_budget_manager.settle(reservation_id=rid, actual_cost_micro_usd=25000, entity_chain=chain, tenant_id=tenant_id, company_id=company_id)
    return LLMGenerationResult(
        status=PortStatus.OK, provider="mock_costed", model="mock-cost-v1", tier=tier,
        text="Costed model output for " + (mission_id or "m"),
        input_tokens=120, output_tokens=80, cost_micro_usd=25000, latency_ms=2.0,
        trace_id=f"tr_{uuid.uuid4().hex[:8]}", sandbox=True,
    )
llm_gateway.generate = _costed_gen

db._init_db()
import api_server
from core.work.mission_runner import durable_mission_runner
durable_mission_runner.start_background_worker(interval_seconds=0.25)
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
                _http(base, "GET", "/readyz", timeout=1.0)
                break
            except Exception:
                time.sleep(0.2)

        st, reg = _http(base, "POST", "/api/auth/register", {
            "email": f"bud_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": "Budget Co",
        })
        assert st == 201, (st, reg)
        owner_tok = reg["token"]
        tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
        old_s = os.environ.get("ZONATA_AUTH_SECRET")
        os.environ["ZONATA_AUTH_SECRET"] = secret
        try:
            agent_tok = UserManager.generate_token({
                "user_id": f"agt_{uuid.uuid4().hex[:6]}",
                "tenant_id": tid,
                "company_id": cid,
                "role": "AGENT",
                "principal_type": "AGENT",
                "permissions": ["*"],
            })
        finally:
            if old_s is None:
                os.environ.pop("ZONATA_AUTH_SECRET", None)
            else:
                os.environ["ZONATA_AUTH_SECRET"] = old_s

        # 1. Mission with budget_minor=1 (1 cent = 10,000 micro-USD < 25,000 call cost) -> 402 MISSION_BUDGET_EXCEEDED
        st_b, body_b = _http(base, "POST", "/api/missions/durable", {
            "objective": "Too expensive",
            "to": ["x@y.test"],
            "subject": "Over budget",
            "budget_minor": 1,
        }, token=agent_tok)
        assert st_b == 402 and body_b.get("code") == "MISSION_BUDGET_EXCEEDED", (st_b, body_b)
        assert body_b["mission"]["execution_state"] == "FAILED"
        assert not sink.exists()

        # 2. Mission with budget_minor=10 (10 cents = 100,000 micro-USD >= 50,000 total) -> COMPLETED + llm_usage recorded!
        st_ok, body_ok = _http(base, "POST", "/api/missions/durable", {
            "objective": "Within budget",
            "to": ["ok@y.test"],
            "subject": "In budget",
            "budget_minor": 10,
        }, token=agent_tok)
        assert st_ok == 201, (st_ok, body_ok)
        mid = body_ok["mission"]["mission_id"]
        aid = body_ok["mission"]["approval_id"]
        st_d, _ = _http(base, "POST", f"/api/approvals/{aid}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st_d == 200
        dl2 = time.time() + 15.0
        final_m = None
        while time.time() < dl2:
            st_g, det = _http(base, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
            assert st_g == 200
            final_m = det["mission"]
            if final_m["execution_state"] == "COMPLETED":
                break
            time.sleep(0.25)
        assert final_m is not None and final_m["execution_state"] == "COMPLETED", final_m
        usage = final_m["outcome"]["llm_usage"]
        assert usage["total_input_tokens"] == 240, usage
        assert usage["total_output_tokens"] == 160, usage
        assert usage["total_cost_micro_usd"] == 50000, usage
        assert usage["budget_minor"] == 10, usage
        assert len(usage["calls"]) == 2
    finally:
        p.terminate()
        try:
            p.wait(timeout=5.0)
        except Exception:
            p.kill()
