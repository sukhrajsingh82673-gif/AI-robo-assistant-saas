"""Step 11 Phase 2 acceptance tests — Brain (Model Gateway/Registry/Eval), Durable Runtimes & Agent Factory."""

import http.server
import json
import os
import socket
import sys
import threading
import unittest
import uuid

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    call_count = 0

    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps({
                "object": "list",
                "data": [
                    {"id": "discovered-open-model-70b", "context_window": 131072, "price_in": 200, "price_out": 600},
                    {"id": "discovered-fast-model-8b", "context_window": 65536, "price_in": 50, "price_out": 150},
                ],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        if self.path == "/v1/chat/completions":
            length = int(self.headers.get("Content-Length", 0))
            _ = self.rfile.read(length) if length else b"{}"
            type(self).call_count += 1
            body = json.dumps({
                "id": f"chatcmpl-{type(self).call_count}",
                "choices": [{"message": {"role": "assistant", "content": '{"result":"live_local_ok"}'}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 45},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class Step11Phase2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.llm import ensure_model_gateway_tables
        ensure_model_gateway_tables()
        cls.port = _free_port()
        cls.mock_server = http.server.ThreadingHTTPServer(("127.0.0.1", cls.port), _MockOpenAIHandler)
        cls.mock_thread = threading.Thread(target=cls.mock_server.serve_forever, daemon=True)
        cls.mock_thread.start()
        cls.mock_base = f"http://127.0.0.1:{cls.port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.mock_server.shutdown()
        cls.mock_server.server_close()

    def test_01_model_discovery_gateway_providers_spend_cap_and_credential_rule(self):
        from core.ports.llm import llm_gateway, ModelTier
        from core.llm.budget import llm_budget_manager, BudgetExhaustionError
        from core.llm.policy import tenant_model_policy, DataPolicyViolationError

        # 1. Dynamic model discovery from local OpenAI-compatible server (no hardcoded business IDs)
        discovered = llm_gateway.discover_models(
            provider="openai_compatible",
            base_url=self.mock_base,
            api_key="test-local-key",
        )
        ids = [m["model_id"] for m in discovered]
        self.assertIn("discovered-open-model-70b", ids)
        self.assertIn("discovered-fast-model-8b", ids)

        # 2. Check all required adapters registered on unified gateway
        supported = llm_gateway.list_supported_providers()
        for p in ("anthropic", "openai", "google", "xai", "openrouter", "openai_compatible", "ollama", "vllm", "llamacpp"):
            self.assertIn(p, supported, f"Missing adapter '{p}' in unified gateway")

        # 3. Real local provider answers with measured tokens, latency & spend cap enforcement
        tid = f"tnt_p2_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_p2_{uuid.uuid4().hex[:8]}"
        tenant_model_policy.set_policy(
            tenant_id=tid,
            company_id=cid,
            allowed_providers=["openai_compatible", "ollama", "sandbox"],
            block_restricted_docs=False,
        )
        from core.db import db
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'P2 T', 0.0)",
                (tid,),
            )
            conn.execute(
                "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, operating_rules, created_at) "
                "VALUES (?, ?, 'P2 Co', 'SaaS', 'NEW', '{\"ai_tenant_data_class\": \"TEST\"}', 0.0)",
                (cid, tid),
            )
            conn.commit()
        llm_budget_manager.set_budget(
            tenant_id=tid,
            company_id=cid,
            entity_type="COMPANY",
            entity_id=cid,
            allocated_micro_usd=20_000,
        )
        before_calls = _MockOpenAIHandler.call_count
        old_env = os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL")
        old_key = os.environ.get("ZONATA_OPENAI_COMPAT_API_KEY")
        os.environ["ZONATA_OPENAI_COMPAT_BASE_URL"] = self.mock_base
        os.environ["ZONATA_OPENAI_COMPAT_API_KEY"] = "test-local-key"
        try:
            res = llm_gateway.generate_with_provider(
                tenant_id=tid,
                company_id=cid,
                provider="openai_compatible",
                model="discovered-open-model-70b",
                tier=ModelTier.WORKER,
                prompt="Summarize quarterly ledger variance.",
                max_tokens=500,
            )
            self.assertEqual(res.provider, "openai_compatible")
            self.assertEqual(res.input_tokens, 120)
            self.assertEqual(res.output_tokens, 45)
            self.assertGreater(res.cost_micro_usd, 0)
            self.assertGreater(_MockOpenAIHandler.call_count, before_calls)

            # Spend cap enforcement stops subsequent calls cleanly
            llm_budget_manager.set_budget(
                tenant_id=tid, company_id=cid, entity_type="COMPANY", entity_id=cid, allocated_micro_usd=1
            )
            with self.assertRaises(BudgetExhaustionError):
                llm_gateway.generate_with_provider(
                    tenant_id=tid,
                    company_id=cid,
                    provider="openai_compatible",
                    model="discovered-open-model-70b",
                    tier=ModelTier.WORKER,
                    prompt="This exceeds spend cap.",
                    max_tokens=500,
                )

            # Credential rule: consumer web/subscription session tokens MUST be rejected
            with self.assertRaises(ValueError):
                llm_gateway.validate_credential_material("openai_compatible", "sk-ant-sid01-consumer-cookie")
            with self.assertRaises(ValueError):
                llm_gateway.validate_endpoint_policy("https://claude.ai/api/organizations")

            # Confidential data sent to disallowed provider MUST fail closed immediately with DataPolicyViolationError
            llm_budget_manager.set_budget(
                tenant_id=tid, company_id=cid, entity_type="COMPANY", entity_id=cid, allocated_micro_usd=20_000
            )
            with self.assertRaises(DataPolicyViolationError):
                llm_gateway.generate_with_provider(
                    tenant_id=tid,
                    company_id=cid,
                    provider="openai",
                    model="gpt-5",
                    tier=ModelTier.WORKER,
                    prompt="Board acquisition confidential brief",
                    document_sensitivities=["CONFIDENTIAL"],
                )
        finally:
            if old_env is None:
                os.environ.pop("ZONATA_OPENAI_COMPAT_BASE_URL", None)
            else:
                os.environ["ZONATA_OPENAI_COMPAT_BASE_URL"] = old_env
            if old_key is None:
                os.environ.pop("ZONATA_OPENAI_COMPAT_API_KEY", None)
            else:
                os.environ["ZONATA_OPENAI_COMPAT_API_KEY"] = old_key

    def test_02_f8_no_pollinations_in_staging_or_prod_and_gateway_consolidation(self):
        from core.llm_runtime import LLMRuntime
        from core.model_gateway_v4 import model_gateway_v4
        from core.model_router_v6 import model_router_v6

        # F8: In staging/production with no provider key/Ollama, embedded_free NEVER hits Pollinations -> NOT_CONFIGURED
        key_vars = ("APP_ENV", "ZONATA_MODEL_PROVIDER", "ZONATA_LLM_PROVIDER", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")
        saved_env = {k: os.environ.get(k) for k in key_vars}
        for k in key_vars:
            os.environ.pop(k, None)
        os.environ["APP_ENV"] = "staging"
        os.environ["ZONATA_MODEL_PROVIDER"] = "embedded_free"
        try:
            rt = LLMRuntime()
            st = rt.status("tnt_staging_probe", "cmp_staging_probe")
            self.assertEqual(st["status"], "NOT_CONFIGURED", f"Staging embedded_free must report NOT_CONFIGURED: {st}")
            self.assertNotIn("pollinations", json.dumps(st).lower())
            out = rt.chat("tnt_staging_probe", "cmp_staging_probe", [{"role": "user", "content": "Hello in staging"}])
            self.assertFalse(out.ok)
            self.assertEqual(out.provider, "NOT_CONFIGURED")

            from core.ports.llm import llm_gateway
            from core.ports.base import PortStatus
            probe_res = llm_gateway.probe()
            self.assertEqual(probe_res.status, PortStatus.NOT_CONFIGURED)
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        # Consolidation check: legacy routers delegate through unified llm_gateway authority
        self.assertTrue(getattr(model_gateway_v4, "uses_unified_gateway", False))
        self.assertTrue(getattr(model_router_v6, "uses_unified_gateway", False))

    def test_03_model_evaluation_engine_gates_cheaper_model_replacement(self):
        from core.ports.llm import llm_gateway

        strong = {
            "model_id": "frontier-model",
            "reasoning": 0.94,
            "tool_call_accuracy": 0.96,
            "coding": 0.93,
            "research": 0.91,
            "hallucination_rate": 0.02,
            "policy_compliance": 1.0,
            "latency_ms": 900.0,
            "cost_micro_usd": 12000,
        }
        weak_cheap = {
            "model_id": "weak-cheap-model",
            "reasoning": 0.61,
            "tool_call_accuracy": 0.65,
            "coding": 0.58,
            "research": 0.60,
            "hallucination_rate": 0.14,
            "policy_compliance": 0.92,
            "latency_ms": 220.0,
            "cost_micro_usd": 400,
        }
        strong_cheap = {
            "model_id": "qualified-efficient-model",
            "reasoning": 0.91,
            "tool_call_accuracy": 0.95,
            "coding": 0.90,
            "research": 0.89,
            "hallucination_rate": 0.02,
            "policy_compliance": 1.0,
            "latency_ms": 280.0,
            "cost_micro_usd": 900,
        }

        d1 = llm_gateway.evaluate_replacement(task_type="coding", incumbent=strong, candidate=weak_cheap)
        self.assertFalse(d1["approved"], "Cheaper model below task threshold must NOT replace stronger model")

        d2 = llm_gateway.evaluate_replacement(task_type="coding", incumbent=strong, candidate=strong_cheap)
        self.assertTrue(d2["approved"], f"Qualified cheaper model above threshold should promote: {d2}")

    def test_04_durable_resume_zero_duplicate_side_effects_langgraph_and_adk(self):
        from core.ports.agent_runtime import AgentSpec, ExecutionContext, AgentRuntimeStatus
        from core.langgraph.adapter import LangGraphRuntimeAdapter
        from core.temporal.activities import temporal_activities
        from core.tools.registry import tool_registry
        from core.authority.types import ActionClass

        side_effect_counts = {"langgraph": 0, "adk": 0}
        tid = f"tnt_dur_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_dur_{uuid.uuid4().hex[:8]}"

        from pydantic import BaseModel
        from core.tools.contract import ToolContract, SideEffectClass

        class _CountIn(BaseModel):
            note: str = "run"

        class _CountOut(BaseModel):
            committed: bool
            count: int

        class _LGCountingTool(ToolContract):
            name = "p2_lg_counting_tool"
            description = "Deterministic counting tool for LangGraph crash recovery"
            side_effect_class = SideEffectClass.WRITE_REVERSIBLE
            required_capability = "database"
            required_action_class = ActionClass.READ_INTERNAL
            input_schema = _CountIn
            output_schema = _CountOut

            def execute(self, tenant_id, company_id, principal_id, args, idempotency_key=None):
                side_effect_counts["langgraph"] += 1
                return _CountOut(committed=True, count=side_effect_counts["langgraph"])

        class _ADKCountingTool(ToolContract):
            name = "p2_adk_counting_tool"
            description = "Deterministic counting tool for ADK-in-Temporal crash recovery"
            side_effect_class = SideEffectClass.WRITE_REVERSIBLE
            required_capability = "database"
            required_action_class = ActionClass.READ_INTERNAL
            input_schema = _CountIn
            output_schema = _CountOut

            def execute(self, tenant_id, company_id, principal_id, args, idempotency_key=None):
                side_effect_counts["adk"] += 1
                return _CountOut(committed=True, count=side_effect_counts["adk"])

        tool_registry.register(_LGCountingTool())
        tool_registry.register(_ADKCountingTool())

        # 1. LangGraph simulated crash mid-workflow (after step 1 committed, crash before step 2 completion)
        lg = LangGraphRuntimeAdapter(sandbox=True)
        run_lg = f"run_lg_{uuid.uuid4().hex[:8]}"
        spec_lg = AgentSpec(
            spec_id="spec_lg_dur",
            name="LG Durable",
            version="1.0.0",
            system_prompt="Verify order cleanly.",
            allowed_tools=["p2_lg_counting_tool"],
            limits={"max_steps": 3},
        )
        ctx_lg = ExecutionContext(
            tenant_id=tid, company_id=cid, actor_id="usr_owner", run_id=run_lg, idempotency_key=f"idem_{run_lg}"
        )
        with self.assertRaises(RuntimeError):
            lg.execute_agent(spec_lg, {"requested_tool": "p2_lg_counting_tool", "simulate_crash_after_cycle": 1}, ctx_lg)
        self.assertEqual(side_effect_counts["langgraph"], 1)

        # Resume after simulated crash -> completes without re-executing committed side effect!
        resumed_lg = lg.execute_agent(spec_lg, {"requested_tool": "p2_lg_counting_tool"}, ctx_lg)
        self.assertEqual(resumed_lg.state, AgentRuntimeStatus.COMPLETED)
        self.assertEqual(side_effect_counts["langgraph"], 1, "Resumed LangGraph workflow MUST NOT duplicate side effect")

        # 2. Google ADK inside Temporal activity simulated crash + resume -> ZERO duplicate side effect!
        run_adk = f"run_adk_{uuid.uuid4().hex[:8]}"
        spec_adk = AgentSpec(
            spec_id="spec_adk_dur",
            name="ADK Supervisor Team",
            version="1.0.0",
            system_prompt="Execute quarter close safely.",
            allowed_tools=["p2_adk_counting_tool"],
            limits={"max_steps": 3},
        )
        ctx_adk = ExecutionContext(
            tenant_id=tid, company_id=cid, actor_id="usr_owner", run_id=run_adk, idempotency_key=f"idem_{run_adk}"
        )
        with self.assertRaises(RuntimeError):
            temporal_activities.adk_team_activity(
                spec=spec_adk,
                input_data={"requested_tool": "p2_adk_counting_tool", "simulate_crash_after_tool": True},
                context=ctx_adk,
            )
        self.assertEqual(side_effect_counts["adk"], 1)

        # Simulate full process restart clearing in-memory ADK session cache
        from core.adk.coordinator import adk_coordinator
        adk_coordinator.session_service._encrypted_sessions.clear()

        resumed_adk = temporal_activities.adk_team_activity(
            spec=spec_adk,
            input_data={"requested_tool": "p2_adk_counting_tool"},
            context=ctx_adk,
        )
        self.assertEqual(resumed_adk.state, AgentRuntimeStatus.COMPLETED)
        self.assertEqual(side_effect_counts["adk"], 1, "Resumed ADK-in-Temporal activity MUST NOT duplicate side effect")

    def test_05_agent_factory_no_fakes_production_gate_and_full_certified_lifecycle(self):
        from agent_factory.api.routes import AgentFactoryRouter, assert_no_fake_agent_factory_ports
        from agent_factory.adapters.fakes import FakeApprovalPort, FakeRuntimePort, FakeWorkforcePort
        from agent_factory.adapters.zonata import ZonataApprovalAdapter, ZonataRuntimeAdapter, ZonataWorkforceAdapter

        router = AgentFactoryRouter()
        self.assertIsInstance(router.approval, ZonataApprovalAdapter)
        self.assertIsInstance(router.runtime, ZonataRuntimeAdapter)
        self.assertIsInstance(router.workforce, ZonataWorkforceAdapter)
        self.assertNotIsInstance(router.approval, FakeApprovalPort)
        self.assertNotIsInstance(router.runtime, FakeRuntimePort)
        self.assertNotIsInstance(router.workforce, FakeWorkforcePort)

        # Staging / production startup gate MUST fail if any fake port is wired
        fake_router = AgentFactoryRouter(allow_fake_override=True)
        fake_router.runtime = FakeRuntimePort()
        old_env = os.environ.get("APP_ENV")
        os.environ["APP_ENV"] = "production"
        try:
            with self.assertRaises(RuntimeError):
                assert_no_fake_agent_factory_ports(fake_router)
        finally:
            if old_env is None:
                os.environ.pop("APP_ENV", None)
            else:
                os.environ["APP_ENV"] = old_env

        # Full certified lifecycle: request -> create/certify -> human approve (self-approve refused!) -> deploy -> run task
        tid = f"tnt_af_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_af_{uuid.uuid4().hex[:8]}"
        create_payload = json.dumps({
            "tenant_id": tid,
            "company_id": cid,
            "request_text": "Automate internal vendor invoice reconciliation report.",
            "role_title": "Finance Reconciliation Specialist",
            "slug": f"fin_recon_{uuid.uuid4().hex[:6]}",
            "created_by": "principal.human.founder",
            "evaluator_id": "principal.evaluator.qa",
        }).encode("utf-8")
        st_c, body_c, _ = router.dispatch(
            "POST",
            "/api/v8/agent-factory/agents/request",
            {"X-Tenant-ID": tid, "X-Company-ID": cid, "X-User-ID": "principal.human.founder"},
            create_payload,
            auth_context={"user_id": "principal.human.founder", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertIn(st_c, (200, 201), body_c)
        agent_id = body_c["agent_id"]
        version_id = body_c["agent_version_id"]

        # Self-approval attempt MUST be refused
        st_self, _, _ = router.dispatch(
            "POST",
            f"/api/v8/agent-factory/releases/{body_c['release_id']}/decide",
            {"X-Tenant-ID": tid, "X-User-ID": "principal.human.founder"},
            json.dumps({"decision": "APPROVED", "decider_id": "principal.human.founder"}).encode("utf-8"),
            auth_context={"user_id": "principal.human.founder", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertIn(st_self, (400, 403))

        # Uncertified deploy MUST be refused
        st_uncert, _, _ = router.dispatch(
            "POST",
            "/api/v8/agent-factory/deployments",
            {"X-Tenant-ID": tid, "X-User-ID": "principal.human.approver"},
            json.dumps({"agent_id": agent_id, "agent_version_id": "ver_uncertified_fake", "tenant_id": tid, "company_id": cid}).encode("utf-8"),
            auth_context={"user_id": "principal.human.approver", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertIn(st_uncert, (400, 403, 404))

        # Independent approver approves -> deploy succeeds -> agent executes a real task
        st_appr, body_appr, _ = router.dispatch(
            "POST",
            f"/api/v8/agent-factory/releases/{body_c['release_id']}/decide",
            {"X-Tenant-ID": tid, "X-User-ID": "principal.human.approver"},
            json.dumps({"decision": "APPROVED", "decider_id": "principal.human.approver", "auto_deploy": True}).encode("utf-8"),
            auth_context={"user_id": "principal.human.approver", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertIn(st_appr, (200, 201), body_appr)
        self.assertTrue(body_appr.get("deployed") or body_appr.get("instance_id"))

        # Certified running agent executes real task through ActionGateway/LLMGateway
        st_exec, body_exec, _ = router.dispatch(
            "POST",
            f"/api/v8/agent-factory/agents/{agent_id}/execute",
            {"X-Tenant-ID": tid, "X-Company-ID": cid, "X-User-ID": "principal.human.approver"},
            json.dumps({"agent_version_id": version_id, "task": "Summarize invoice variance checks", "tenant_id": tid, "company_id": cid}).encode("utf-8"),
            auth_context={"user_id": "principal.human.approver", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertEqual(st_exec, 200, body_exec)
        self.assertEqual(body_exec.get("state"), "COMPLETED")

        # Non-approver (employee) and AI principal MUST be refused on release approval/deploy/kill
        st_role, _, _ = router.dispatch(
            "POST",
            "/api/v8/agent-factory/deployments",
            {"X-Tenant-ID": tid, "X-Company-ID": cid, "X-User-ID": "principal.human.staff"},
            json.dumps({"agent_id": agent_id, "agent_version_id": version_id}).encode("utf-8"),
            auth_context={"user_id": "principal.human.staff", "tenant_id": tid, "company_id": cid, "role": "EMPLOYEE", "principal_type": "HUMAN"},
        )
        self.assertEqual(st_role, 403)

        # Unauthenticated HTTP server dispatch MUST be refused
        st_unauth, _, _ = router.dispatch(
            "POST",
            "/api/v8/agent-factory/agents/request",
            {"X-Tenant-ID": tid, "X-Company-ID": cid, "X-User-ID": "spoofed", "X-From-Http-Server": "1"},
            create_payload,
            auth_context=None,
        )
        self.assertEqual(st_unauth, 401)

        # Spoofed created_by MUST be refused
        spoof_payload = json.dumps({
            "request_text": "Automate internal vendor invoice reconciliation report.",
            "created_by": "principal.victim",
        }).encode("utf-8")
        st_spoof, _, _ = router.dispatch(
            "POST",
            "/api/v8/agent-factory/agents/request",
            {"X-Company-ID": cid},
            spoof_payload,
            auth_context={"user_id": "principal.attacker", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertEqual(st_spoof, 403)

        # DLP firewall blocks private keys fail-closed on /execute and /request
        st_dlp, body_dlp, _ = router.dispatch(
            "POST",
            f"/api/v8/agent-factory/agents/{agent_id}/execute",
            {"X-Company-ID": cid},
            json.dumps({
                "agent_version_id": version_id,
                "task": "Export -----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA...\n-----END RSA PRIVATE KEY-----",
            }).encode("utf-8"),
            auth_context={"user_id": "principal.human.approver", "tenant_id": tid, "company_id": cid, "role": "OWNER"},
        )
        self.assertEqual(st_dlp, 403, body_dlp)

        # Cross-tenant evidence isolation
        ev_id = body_exec["evidence_id"]
        st_xev, _, _ = router.dispatch(
            "GET",
            f"/api/v8/agent-factory/evidence/{ev_id}",
            {"X-Company-ID": "cmp_other"},
            b"",
            auth_context={"user_id": "principal.other", "tenant_id": "tnt_other", "company_id": "cmp_other", "role": "OWNER"},
        )
        self.assertEqual(st_xev, 404)

    def test_06_confidential_policy_and_additive_migration_rollback(self):
        import sqlite3
        from core.llm.policy import tenant_model_policy, DataPolicyViolationError

        tid = f"tnt_pol_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_pol_{uuid.uuid4().hex[:8]}"
        tenant_model_policy.set_policy(
            tenant_id=tid,
            company_id=cid,
            allowed_providers=["openai", "ollama"],
            block_restricted_docs=True,
        )
        # CONFIDENTIAL must be rejected on external provider even when provider is in allowed_providers
        with self.assertRaises(DataPolicyViolationError):
            tenant_model_policy.validate_dispatch(
                tenant_id=tid,
                company_id=cid,
                provider="openai",
                document_sensitivities=["CONFIDENTIAL"],
            )
        # Allowed on sovereign local ollama
        tenant_model_policy.validate_dispatch(
            tenant_id=tid,
            company_id=cid,
            provider="ollama",
            document_sensitivities=["CONFIDENTIAL"],
        )

        # Test additive common migration apply & clean rollback on isolated SQLite
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        up_path = os.path.join(repo_root, "migrations", "common", "0039_step11_p2_model_registry_adk_sessions.sql")
        dn_path = os.path.join(repo_root, "migrations", "common", "0039_step11_p2_model_registry_adk_sessions.down.sql")
        conn = sqlite3.connect(":memory:")
        with open(up_path, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertIn("llm_model_registry", tables)
        self.assertIn("adk_sessions", tables)
        with open(dn_path, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        tables_after = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertNotIn("llm_model_registry", tables_after)
        self.assertNotIn("adk_sessions", tables_after)
        conn.close()

        # Verify MigrationManager excludes .down.sql scripts and deduplicates versions across common+dialect
        from migrations.migration_manager import MigrationManager
        mm = MigrationManager()
        for dialect_name in ("sqlite", "postgresql"):
            avail = mm.get_available_migrations(dialect_name)
            versions = [v for v, _, _ in avail]
            fnames = [os.path.basename(p) for _, _, p in avail]
            self.assertEqual(len(versions), len(set(versions)), f"Duplicate migration versions in {dialect_name}: {versions}")
            self.assertFalse(any(f.endswith(".down.sql") for f in fnames), f"Rollback file leaked into available {dialect_name} migrations")
            self.assertIn("0039", versions)


if __name__ == "__main__":
    unittest.main()
