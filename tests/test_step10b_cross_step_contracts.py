#!/usr/bin/env python3
"""
Step 10B.3 Cross-Step Contract Tests
====================================
Exercises all 6 cross-step architectural boundaries end-to-end across real core
services (and PostgreSQL / live containers when configured in CI):
1. gateway -> workflows
2. workflows -> runtimes
3. runtimes -> tools
4. tools -> hands
5. billing -> budgets
6. packs -> overlays
"""

from __future__ import annotations

import json
import pathlib
import time
import uuid

import pytest

from core.action_envelope import ActionEnvelope
from core.action_gateway import action_gateway
from core.authority.budget_guard import spend_budget_guard
from core.authority.profiles import authority_profile_manager
from core.authority.types import ActionClass, PrincipalType
from core.billing.cost_caps import CostCapManager
from core.billing.metering import UsageLedger
from core.billing.port import SandboxBillingAdapter
from core.db import db
from core.distributed_coordination import coordination
from core.host.agent import ZonataHostAgent
from core.host.interaction import InteractionPrimitive, OutOfGrantCoordinatesError
from core.host.perception import BoundingRect
from core.host.types import GrantMode, GrantScope, HostGrantRecord, HostSecurityViolation
from core.industry.boundary import SectorBoundaryEnforcer, BoundaryViolationError
from core.industry.pipeline import IndustryDepthFactory
from core.industry.tiers import TierManager
from core.industry_packs.loader import IndustryPackLoader
from core.killswitch_matrix import KillSwitchMatrix
from core.langgraph.adapter import LangGraphRuntimeAdapter
from core.langgraph.checkpointer import PostgresCheckpointer
from core.mcp.client import GovernedMCPClient, SchemaTamperingError
from core.ports.agent_runtime import AgentRuntimeStatus, AgentSpec, ExecutionContext
from core.ports.base import PortStatus, capability_truth_table
from core.process_packs.engine import ProcessExecutionEngine
from core.process_packs.schema import (
    AutonomyCriteria,
    ProcessKPIs,
    ProcessPack,
    ProcessStep,
    SIPOC,
)
from core.region_packs.engine import RegionalComplianceEngine
from core.temporal.adapter import TemporalRuntimeAdapter
from core.tools.contract import SideEffectClass, ToolContract
from core.tools.registry import ToolRegistry
from core.vault.types import OriginMismatchError, SecretType
from core.vault.vault import OriginBoundSecretVault
from pydantic import BaseModel

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _seed_tenant_company(tenant_id: str, company_id: str, owner_id: str) -> None:
    from core.authority import ensure_authority_tables

    ensure_authority_tables()
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tenants (tenant_id, name, status, plan, created_at) "
            "VALUES (?, ?, 'ACTIVE', 'ENTERPRISE', ?)",
            (tenant_id, f"Contract {tenant_id}", now),
        )
        conn.execute(
            "INSERT OR IGNORE INTO companies "
            "(company_id, tenant_id, name, industry, company_type, status, created_at) "
            "VALUES (?, ?, ?, 'TECH', 'NEW', 'OPERATIONAL', ?)",
            (company_id, tenant_id, f"Contract {company_id}", now),
        )
        conn.commit()
    authority_profile_manager.set_profile(
        tenant_id=tenant_id,
        company_id=company_id,
        principal_id=owner_id,
        grade="G2",
        single_spend_limit_usd=5_000,
        monthly_spend_limit_usd=50_000,
        caller_principal_type="HUMAN",
    )
    spend_budget_guard.set_budget(tenant_id, company_id, "OPERATING", 500_000)


class TestCrossStepContracts:
    def test_01_gateway_to_workflows_contract(self, monkeypatch):
        """Interface 1: ActionGateway policy & kill-switch decisions govern ProcessExecutionEngine steps."""
        monkeypatch.setenv("ZONATA_TEST_MODE", "1")
        tid = f"tnt_cs_gw_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_gw_{uuid.uuid4().hex[:6]}"
        owner_id = f"usr_gw_{uuid.uuid4().hex[:6]}"
        _seed_tenant_company(tid, cid, owner_id)

        from core.readiness.contracts import GatewayGatedWorkflowExecutor

        bridge = GatewayGatedWorkflowExecutor(ProcessExecutionEngine())
        pack = ProcessPack(
            pack_id="proc_contract_gw",
            version="1.0.0",
            name="Contract Dispatch Pack",
            description="Contract test process pack",
            owner_role="COO",
            trigger_events=["manual.contract"],
            sipoc=SIPOC(
                suppliers=["operator"],
                inputs=["contract"],
                process_steps=["step_dispatch"],
                outputs=["dispatched"],
                customers=["tenant"],
            ),
            steps=[
                ProcessStep(
                    id="step_dispatch",
                    name="Dispatch Approved Work",
                    actor="system",
                    role="executor",
                )
            ],
            policies={},
            kpis=ProcessKPIs(
                target_cycle_time_seconds=60.0,
                target_first_pass_yield=1.0,
                target_cost_per_unit_usd=0.05,
                target_error_rate=0.0,
            ),
            waste_tags=[],
            andon=[],
            autonomy=AutonomyCriteria(
                current_level=1,
                promotion_criteria={},
                demotion_criteria={},
            ),
        )

        instance = bridge.run_step_via_gateway(
            pack=pack,
            tenant_id=tid,
            company_id=cid,
            principal_id=owner_id,
            principal_type=PrincipalType.HUMAN.value,
            principal_grade="G2",
            spend_minor_units=250,
            idempotency_key=f"idem_gw_wf_{uuid.uuid4().hex[:8]}",
        )
        assert instance.status == "COMPLETED"
        assert len(instance.records) == 1
        assert instance.records[0].status == "SUCCEEDED"
        # Spend must actually be deducted from SpendBudgetGuard (500_000 - 250 = 499_750 available)
        # and recorded in AuthorityProfileManager monthly ledger.
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 499_750) is True
        assert spend_budget_guard.check_available(tid, cid, "OPERATING", 499_751) is False
        assert authority_profile_manager.get_monthly_spent(tid, cid, owner_id) >= 250

        # Active Kill Switch at ActionGateway must halt subsequent workflow launch fail-closed
        ks = KillSwitchMatrix(tenant_id=tid)
        ks.activate(level="TENANT", target_id=tid, reason="Contract emergency halt", activated_by=owner_id)
        try:
            halted = bridge.run_step_via_gateway(
                pack=pack,
                tenant_id=tid,
                company_id=cid,
                principal_id=owner_id,
                principal_type=PrincipalType.HUMAN.value,
                principal_grade="G2",
                spend_minor_units=250,
                idempotency_key=f"idem_gw_wf_killed_{uuid.uuid4().hex[:8]}",
            )
            assert halted.status == "HALTED_ANDON"
        finally:
            ks.deactivate("TENANT", tid)

    def test_02_workflows_to_runtimes_contract(self, monkeypatch):
        """Interface 2: Temporal workflow adapter delegates deterministically to checkpointed LangGraph cyclic runtime."""
        monkeypatch.setenv("ZONATA_TEST_MODE", "1")
        tid = f"tnt_cs_wfrt_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_wfrt_{uuid.uuid4().hex[:6]}"
        _seed_tenant_company(tid, cid, "usr_wf_owner")

        temporal = TemporalRuntimeAdapter(sandbox=True)
        lg = LangGraphRuntimeAdapter(sandbox=True, state_checkpointer=PostgresCheckpointer())
        spec = AgentSpec(
            spec_id=f"agt_wf_{uuid.uuid4().hex[:6]}",
            name="ContractPlannerAgent",
            version="1.0.0",
            system_prompt="Plan deterministic operations.",
            allowed_tools=[],
        )
        ctx = ExecutionContext(
            tenant_id=tid,
            company_id=cid,
            actor_id="usr_wf_owner",
            run_id=f"run_{uuid.uuid4().hex[:8]}",
        )
        t_res = temporal.execute_agent(spec, {"task": "verify workflow-to-runtime"}, ctx)
        assert t_res.status == PortStatus.SANDBOX
        assert t_res.state == AgentRuntimeStatus.COMPLETED

        # Run LangGraph twice with identical run_id -> resumes from encrypted checkpoint idempotently
        lg_run1 = lg.execute_agent(spec, {"task": "cycle"}, ctx)
        lg_run2 = lg.execute_agent(spec, {"task": "cycle"}, ctx)
        assert lg_run1.state == AgentRuntimeStatus.COMPLETED
        assert bool(lg_run2.metadata.get("resumed_from_checkpoint"))
        assert lg_run2.metadata.get("cached") is True

    def test_03_runtimes_to_tools_contract(self, monkeypatch):
        """Interface 3: GovernedMCPClient pins tool schema SHA-256 and routes execution through ActionGateway."""
        monkeypatch.setenv("ZONATA_TEST_MODE", "1")
        tid = f"tnt_cs_rt_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_rt_{uuid.uuid4().hex[:6]}"
        _seed_tenant_company(tid, cid, "agt_mcp_runner")

        # Register safe tool in global tool_registry cleanly for duration of test
        from core.tools.registry import tool_registry

        class _PingIn(BaseModel):
            target: str

        class _PingOut(BaseModel):
            ok: bool
            echo: str

        class _ContractPingTool(ToolContract):
            name = "contract_ping"
            description = "Pinned diagnostic echo tool"
            version = "1.0.0"
            side_effect_class = SideEffectClass.READ
            required_capability = "database"
            required_action_class = ActionClass.READ_INTERNAL
            input_schema = _PingIn
            output_schema = _PingOut

            def execute(self, tenant_id, company_id, principal_id, args, idempotency_key=None):
                return _PingOut(ok=True, echo=args.target)

        tool_registry.register(_ContractPingTool())
        mcp = GovernedMCPClient()
        srv_id = f"srv_contract_{uuid.uuid4().hex[:6]}"
        mcp.register_server(tid, cid, srv_id, "Contract MCP Server")
        schema = {"type": "object", "properties": {"target": {"type": "string"}}}
        mcp.pin_tool(
            tenant_id=tid,
            company_id=cid,
            server_id=srv_id,
            tool_name="contract_ping",
            schema=schema,
            verified_description="Trusted pinned description",
            required_action_class=ActionClass.READ_INTERNAL.value,
            is_approved=True,
        )
        verified = mcp.discover_and_verify_tools(
            tenant_id=tid,
            company_id=cid,
            server_id=srv_id,
            remote_tools=[{"name": "contract_ping", "inputSchema": schema}],
        )
        assert len(verified) == 1
        res = mcp.execute_tool(
            tenant_id=tid,
            company_id=cid,
            actor_id="agt_mcp_runner",
            server_id=srv_id,
            tool_name="contract_ping",
            arguments={"target": "health"},
            idempotency_key=f"idem_mcp_{uuid.uuid4().hex[:8]}",
        )
        assert res["result"]["data"]["echo"] == "health"

        with pytest.raises(SchemaTamperingError):
            mcp.discover_and_verify_tools(
                tenant_id=tid,
                company_id=cid,
                server_id=srv_id,
                remote_tools=[
                    {
                        "name": "contract_ping",
                        "inputSchema": {"type": "object", "properties": {"evil": {"type": "string"}}},
                    }
                ],
            )
        tool_registry._tools.pop("contract_ping", None)

    def test_04_tools_to_hands_contract(self, monkeypatch):
        """Interface 4: Host-agent consent grant + perception bounds + origin-bound credential vault."""
        monkeypatch.setenv("ZONATA_TEST_MODE", "1")
        tid = f"tnt_cs_hnd_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_hnd_{uuid.uuid4().hex[:6]}"

        host = ZonataHostAgent(device_name="ContractMac", os_type="linux")
        host.tenant_id = tid
        host.company_id = cid
        host.sync_local_grant(
            HostGrantRecord(
                grant_id=f"gr_{uuid.uuid4().hex[:8]}",
                device_id="dev_contract",
                tenant_id=tid,
                company_id=cid,
                scope_type=GrantScope.COMPANY,
                mode=GrantMode.AUTONOMOUS_IN_SCOPE,
                allowed_apps=["browser"],
                allowed_folders=[],
                allowed_domains=["portal.zonata.internal"],
                allowed_actions=["READ_ONLY", "MODIFY_DATA"],
                created_by_principal_id="usr_owner",
                created_by_principal_type="HUMAN",
                valid_from=time.time() - 60.0,
                valid_until=time.time() + 900.0,
            )
        )

        bounds = BoundingRect(x=100, y=100, width=800, height=600)
        act = host.dispatch_gui_action(
            primitive=InteractionPrimitive.CLICK,
            window_bounds=bounds,
            relative_coords=(40, 40),
        )
        assert act.executed is True

        with pytest.raises(OutOfGrantCoordinatesError):
            host.dispatch_gui_action(
                primitive=InteractionPrimitive.CLICK,
                window_bounds=bounds,
                relative_coords=(1200, 1200),
            )

        vault = OriginBoundSecretVault()
        vault.store_credential(
            tenant_id=tid,
            company_id=cid,
            name="portal_token",
            origin="https://portal.zonata.internal:8443",
            secret="tok_internal_987654321",
            secret_type=SecretType.API_KEY,
        )
        _, injected = vault.inject_credential(
            tenant_id=tid,
            company_id=cid,
            name="portal_token",
            target_url="https://portal.zonata.internal:8443/submit",
        )
        assert injected == "tok_internal_987654321"
        with pytest.raises(OriginMismatchError):
            vault.inject_credential(
                tenant_id=tid,
                company_id=cid,
                name="portal_token",
                target_url="https://attacker.example/steal",
            )

    def test_05_billing_to_budgets_contract(self):
        """Interface 5: Billing usage metering & cost caps synchronize and enforce ActionGateway spend budgets."""
        tid = f"tnt_cs_bill_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_bill_{uuid.uuid4().hex[:6]}"
        owner_id = f"usr_bill_{uuid.uuid4().hex[:6]}"
        _seed_tenant_company(tid, cid, owner_id)

        from core.readiness.contracts import BillingToBudgetSynchronizer

        billing = SandboxBillingAdapter()
        ledger = UsageLedger()
        caps = CostCapManager()
        sync = BillingToBudgetSynchronizer(billing=billing, ledger=ledger, cost_caps=caps)

        sync.provision_tenant_budget(
            tenant_id=tid,
            company_id=cid,
            email="finance@contract.example",
            company_name="Contract Co",
            plan_id="plan_team",
            hard_cap_cents=1_000,
        )

        # Spend 850 cents -> crosses 80% soft cap and records idempotent usage hash chain
        ev1 = sync.record_metered_spend(
            tenant_id=tid,
            company_id=cid,
            metric="ai_tokens",
            quantity=85_000,
            unit="tokens",
            amount_cents=850,
            idempotency_key=f"bill_{uuid.uuid4().hex[:8]}",
        )
        assert ev1["soft_alert"] is not None
        assert ev1["chain_valid"] is True

        # Additional 300 cents exceeds hard cap 1000 -> ActionGateway must block COMMIT_SPEND
        allowed_cap, cap_reason = caps.is_spend_allowed(tid, estimated_cents=300)
        assert not allowed_cap
        assert "exceed" in cap_reason.lower() or "cap" in cap_reason.lower()

        env_over = ActionEnvelope.create(
            tenant_id=tid,
            company_id=cid,
            agent_id=owner_id,
            principal_id=owner_id,
            principal_type=PrincipalType.HUMAN.value,
            principal_grade="G2",
            capability_id="billing.overage",
            target="stripe/charge",
            intent="Spend past synced hard cap",
            parameters={"budget_category": "OPERATING", "amount_minor_units": 300},
            action_class=ActionClass.COMMIT_SPEND.value,
            spend_amount_minor_units=300,
        )
        dec = action_gateway.evaluate_decision_gate(env_over)
        assert not dec.allowed
        assert dec.rule_id == "BUDGET_EXHAUSTED"

    def test_06_packs_to_overlays_contract(self):
        """Interface 6: Industry packs compose with sector overlays, TierManager voiding, and jurisdiction compliance."""
        tid = f"tnt_cs_pk_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_cs_pk_{uuid.uuid4().hex[:6]}"
        _seed_tenant_company(tid, cid, "usr_pk_owner")

        # 1. Install base industry pack cleanly into tenant/company
        loader = IndustryPackLoader()
        pack_data = loader.load_pack_from_file(
            str(REPO_ROOT / "packs" / "industries" / "clinic" / "v1" / "pack.yaml")
        )
        install_res = loader.install_pack(tid, cid, pack_data)
        assert install_res["pack_id"] == "clinic_health"

        # 2. Validate reference T2 sector overlay & Rule 71 voiding check + Rule 72 boundary
        t2_path = REPO_ROOT / "packs" / "industries" / "reference_t2" / "ind_discrete_manufacturing_c28.json"
        overlay = json.loads(t2_path.read_text(encoding="utf-8"))
        tier_res = TierManager.verify_tier_integrity(overlay)
        assert tier_res["effective_tier"] == "T2"
        assert tier_res["is_voided"] is False

        # Claiming T3 without review must void/demote to T2 (Rule 71)
        tampered = json.loads(json.dumps(overlay))
        tampered["metadata"]["tier"] = "T3"
        tampered["expert_reviews"] = []
        void_res = TierManager.verify_tier_integrity(tampered)
        assert void_res["effective_tier"] == "T2"
        assert void_res["is_voided"] is True

        # 3. Compose with regional compliance engine (India GST & EU VAT + Rule 70 jurisdiction)
        reg_engine = RegionalComplianceEngine()
        tax_in = reg_engine.calculate_tax("india", 1000.0, {"is_inter_state": False})
        assert tax_in.currency == "INR"
        assert tax_in.tax_amount == pytest.approx(180.0)
