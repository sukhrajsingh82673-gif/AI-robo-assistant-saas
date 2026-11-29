#!/usr/bin/env python3
"""
Step 10B Rule 85 Failing-First Regression Suite (fix-001 through fix-005)
=========================================================================
Each test class captures a concrete defect in protected Steps 1-9 code so it is
reproduced failing first before the corresponding numbered `fix-<id>` patch is
applied, and re-verified passing afterward.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from decimal import Decimal
import pytest

from core.action_envelope import ActionEnvelope
from core.action_gateway import action_gateway, ActionGatewayRejection
from core.authority.approvals import approvals_manager
from core.authority.budget_guard import spend_budget_guard
from core.authority.profiles import authority_profile_manager
from core.authority.types import ActionClass, PrincipalType
from core.db import db
from core.agents.certification import certification_service
from core.verification.layers import (
    HumanVerificationLayer,
    LayerResultStatus,
    PeerModelVerificationLayer,
)
from core.work import (
    TaskCreateRequest,
    ensure_work_kernel_tables,
    workforce_work_service,
)
from core.sop.executor import SOPExecutor, SOPStepExecutionError
from core.sop.types import SOPStepType
from core.vault.types import PrivilegeLevel, SecretType
from core.vault.vault import OriginBoundSecretVault


def _seed_scope(tenant_id: str, company_id: str, owner_id: str = "usr_owner_10b") -> None:
    from core.authority import ensure_authority_tables
    from core.agents import ensure_agent_runtime_tables

    ensure_authority_tables()
    ensure_agent_runtime_tables()
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tenants (tenant_id, name, status, plan, created_at) "
            "VALUES (?, ?, 'ACTIVE', 'ENTERPRISE', ?)",
            (tenant_id, f"Tenant {tenant_id}", now),
        )
        conn.execute(
            "INSERT OR IGNORE INTO companies "
            "(company_id, tenant_id, name, industry, company_type, status, created_at) "
            "VALUES (?, ?, ?, 'TECH', 'NEW', 'OPERATIONAL', ?)",
            (company_id, tenant_id, f"Company {company_id}", now),
        )
        conn.commit()
    authority_profile_manager.set_profile(
        tenant_id=tenant_id,
        company_id=company_id,
        principal_id=owner_id,
        grade="G2",
        single_spend_limit_usd=5000,
        monthly_spend_limit_usd=20,
        caller_principal_type="HUMAN",
    )


class TestFix001ActionGatewayBudgetAndDecimal:
    """fix-001: Decimal minor-unit precision, failed-spend release, and monthly limits."""

    def test_01_decimal_spend_avoids_float_truncation(self):
        env = ActionEnvelope.create(
            tenant_id=f"tnt_10b_{uuid.uuid4().hex[:6]}",
            company_id=f"cmp_10b_{uuid.uuid4().hex[:6]}",
            agent_id="agt_10b_dec",
            capability_id="billing.spend",
            target="vendor/invoice",
            intent="Exact cent spend check",
            parameters={"amount_usd": "1.13"},
            action_class=ActionClass.COMMIT_SPEND.value,
        )
        assert hasattr(action_gateway, "_spend_amount_minor_units"), (
            "ActionGateway missing Decimal-based _spend_amount_minor_units helper"
        )
        assert action_gateway._spend_amount_minor_units(env) == 113

    def test_02_failed_execution_releases_budget_and_monthly_limit_enforced(self):
        tid = f"tnt_10b_b_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_b_{uuid.uuid4().hex[:6]}"
        owner_id = f"usr_10b_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, cid, owner_id)
        spend_budget_guard.set_budget(tid, cid, "OPERATING", 2_000)

        def _failing_executor(envelope, credential):
            raise RuntimeError("Downstream card processor timeout")

        prefix = "billing."
        orig = action_gateway._subsystem_executors.get(prefix)
        action_gateway.register_subsystem_executor(prefix, _failing_executor)
        try:
            fail_env = ActionEnvelope.create(
                tenant_id=tid,
                company_id=cid,
                agent_id=owner_id,
                principal_id=owner_id,
                principal_type=PrincipalType.HUMAN.value,
                principal_grade="G2",
                capability_id="billing.spend",
                target="card/charge",
                intent="Failed charge should not burn budget",
                parameters={"budget_category": "OPERATING", "amount_minor_units": 1_500},
                action_class=ActionClass.COMMIT_SPEND.value,
                spend_amount_minor_units=1_500,
            )
            outcome = action_gateway.execute_action(fail_env)
            assert outcome["status"] == "FAILED"
            assert hasattr(spend_budget_guard, "check_available"), "BudgetGuard missing check_available"
            assert spend_budget_guard.check_available(tid, cid, "OPERATING", 2_000)

            # Second check: monthly limit is $20 (2000 cents). Record 1800 spent -> +500 must fail.
            authority_profile_manager.record_spend(tid, cid, owner_id, 1_800)
            over_monthly = ActionEnvelope.create(
                tenant_id=tid,
                company_id=cid,
                agent_id=owner_id,
                principal_id=owner_id,
                principal_type=PrincipalType.HUMAN.value,
                principal_grade="G2",
                capability_id="billing.spend",
                target="card/charge",
                intent="Exceed monthly limit",
                parameters={"budget_category": "OPERATING", "amount_minor_units": 500},
                action_class=ActionClass.COMMIT_SPEND.value,
                spend_amount_minor_units=500,
            )
            decision = action_gateway.evaluate_decision_gate(over_monthly)
            assert not decision.allowed
            assert decision.rule_id == "MONTHLY_LIMIT_EXCEEDED"
        finally:
            if orig is None:
                action_gateway._subsystem_executors.pop(prefix, None)
            else:
                action_gateway._subsystem_executors[prefix] = orig

    def test_03_pg_0036_rls_and_ensure_authority_tables(self):
        from pathlib import Path
        import core.authority as auth_mod

        sql_path = Path("migrations/pg/0036_step10_spend_budgets_and_ledger.sql")
        sql_text = sql_path.read_text(encoding="utf-8")
        assert "ALTER TABLE company_spend_budgets FORCE ROW LEVEL SECURITY;" in sql_text
        assert "ALTER TABLE authority_spend_ledger FORCE ROW LEVEL SECURITY;" in sql_text
        assert "current_setting('zonata.tenant_id', true)" in sql_text
        assert "app.current_tenant" not in sql_text

        class _FakePgConn:
            def __init__(self):
                self.sqls = []
            def execute(self, sql, params=()):
                self.sqls.append(sql)
                return type("Cur", (), {"fetchone": lambda self: None, "fetchall": lambda self: []})()
            def commit(self):
                pass

        fake_conn = _FakePgConn()
        orig_dialect = auth_mod.db.dialect
        orig_ready = auth_mod.db.pg_tables_ready
        try:
            auth_mod.db.dialect = auth_mod.DatabaseDialect.POSTGRESQL
            auth_mod.db.pg_tables_ready = lambda conn, *tables: False
            auth_mod.ensure_authority_tables(fake_conn)
        finally:
            auth_mod.db.dialect = orig_dialect
            auth_mod.db.pg_tables_ready = orig_ready
        joined = "\n".join(fake_conn.sqls)
        assert "company_spend_budgets" in joined
        assert "authority_spend_ledger" in joined


class TestFix002AgentCertAndCompanyScope:
    """fix-002: Reject spoofed self-certification in agent specs and enforce company scoping."""

    def test_01_embedded_spec_self_certification_is_ignored(self):
        tid = f"tnt_10b_cert_{uuid.uuid4().hex[:6]}"
        agent_id = f"agt_spoof_{uuid.uuid4().hex[:6]}"
        spoof_spec = {
            "metadata": {"certification_status": "CERTIFIED"},
            "tests": {"author_cases": [{"name": "self_test", "passed": True}]},
        }
        certified, status, _ = certification_service.is_certified(
            agent_id=agent_id,
            tenant_id=tid,
            company_id="comp_a",
            spec=spoof_spec,
        )
        assert certified is False
        assert status == "UNCERTIFIED"

    def test_02_certification_is_company_scoped(self):
        tid = f"tnt_10b_cs_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, "comp_alpha")
        _seed_scope(tid, "comp_beta")
        agent_id = f"agt_scoped_{uuid.uuid4().hex[:6]}"
        certification_service.record_certification(
            agent_id=agent_id,
            tenant_id=tid,
            company_id="comp_alpha",
            status="CERTIFIED",
            test_records=[{"task_id": "t1", "result": "PASSED"}],
        )
        ok_alpha, _, _ = certification_service.is_certified(
            agent_id=agent_id, tenant_id=tid, company_id="comp_alpha"
        )
        ok_beta, status_beta, _ = certification_service.is_certified(
            agent_id=agent_id, tenant_id=tid, company_id="comp_beta"
        )
        assert ok_alpha is True
        assert ok_beta is False
        assert status_beta == "UNCERTIFIED"

    def test_03_pg_0037_rls_tenant_scoped_class_and_ensure_agent_tables(self):
        from pathlib import Path
        import core.agents as agents_mod

        sql_path = Path("migrations/pg/0037_step10_agent_cert_company_scope.sql")
        sql_text = sql_path.read_text(encoding="utf-8")
        assert "ALTER TABLE agent_company_certifications FORCE ROW LEVEL SECURITY;" in sql_text
        assert "current_setting('zonata.tenant_id', true)" in sql_text
        assert "app.current_tenant" not in sql_text

        svc = agents_mod.certification_service
        assert getattr(svc.is_certified, "_tenant_scoped", False) is True
        assert getattr(svc.record_certification, "_tenant_scoped", False) is True

        class _FakePgConn:
            def __init__(self):
                self.sqls = []
            def execute(self, sql, params=()):
                self.sqls.append(sql)
                return type("Cur", (), {"fetchone": lambda self: None, "fetchall": lambda self: []})()
            def commit(self):
                pass

        fake_conn = _FakePgConn()
        orig_dialect = agents_mod.db.dialect
        orig_ready = getattr(agents_mod.db, "pg_tables_ready", None)
        try:
            agents_mod.db.dialect = agents_mod.DatabaseDialect.POSTGRESQL
            agents_mod.db.pg_tables_ready = lambda conn, *tables: False
            agents_mod.ensure_agent_runtime_tables(fake_conn)
        finally:
            agents_mod.db.dialect = orig_dialect
            if orig_ready is not None:
                agents_mod.db.pg_tables_ready = orig_ready
        joined = "\n".join(fake_conn.sqls)
        assert "agent_company_certifications" in joined


class TestFix003VerificationApprovalsAndSop:
    """fix-003: Refuse hardcoded peer score, caller human_decision, unverified task complete, SOP stubs, and role/quorum bypasses."""

    def test_01_peer_layer_without_critic_does_not_hardcode_pass(self):
        res = PeerModelVerificationLayer.evaluate(
            tenant_id="tnt_10b_v",
            company_id="cmp_10b_v",
            task={"id": "tsk_1", "assignee_id": "agt_worker"},
            invoker_id="verifier_sys",
            submission_data={"deliverable": {"foo": "bar"}},
            config={},
        )
        assert res.status != LayerResultStatus.PASSED

    def test_02_human_layer_ignores_caller_supplied_human_decision(self):
        ensure_work_kernel_tables()
        tid = f"tnt_10b_h_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_h_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, cid)
        created = workforce_work_service.create_task(
            tid,
            cid,
            TaskCreateRequest(title="Sensitive Audit", objective="Check spoof", owner_id="usr_owner_10b"),
        )
        res = HumanVerificationLayer.evaluate(
            tenant_id=tid,
            company_id=cid,
            task=created,
            invoker_id="verifier_sys",
            submission_data={
                "human_decision": {"decision": "APPROVED", "actor_role": "OWNER"}
            },
        )
        assert res.status == LayerResultStatus.SKIPPED
        assert res.rule_name == "HUMAN_INBOX_CREATED"

    def test_02b_human_layer_rejects_ai_worker_resolver_prefix(self):
        from core.work.inbox import human_inbox_service, InboxItemType

        ensure_work_kernel_tables()
        tid = f"tnt_10b_hi_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_hi_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, cid)
        created = workforce_work_service.create_task(
            tid, cid, TaskCreateRequest(title="AI Resolver Check", objective="Block non-human resolver", owner_id="usr_owner_10b")
        )
        item = human_inbox_service.create_item(
            tenant_id=tid,
            company_id=cid,
            item_type=InboxItemType.TASK_APPROVAL,
            title="Review",
            context_data={},
            target_principal_type="OWNER",
            target_principal_id="principal_owner",
            decision_needed="APPROVE_OR_REJECT",
            task_id=created["id"],
        )
        human_inbox_service.resolve(
            tid,
            cid,
            item["id"],
            actor_id="ai_worker",
            resolution_data={"decision": "APPROVED"},
        )
        res = HumanVerificationLayer.evaluate(
            tenant_id=tid,
            company_id=cid,
            task=created,
            invoker_id="verifier_sys",
            submission_data={},
        )
        assert res.status == LayerResultStatus.FAILED
        assert res.rule_name == "HUMAN_INBOX_INVALID_RESOLVER"

    def test_03_verify_task_completed_requires_persisted_passed_report(self):
        ensure_work_kernel_tables()
        tid = f"tnt_10b_w_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_w_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, cid)
        task = workforce_work_service.create_task(
            tid,
            cid,
            TaskCreateRequest(title="Require Report", objective="Truth gate", owner_id="usr_owner_10b"),
        )
        workforce_work_service.assign_task(tid, cid, task["id"], "pos_worker", actor_id="usr_owner_10b")
        workforce_work_service.accept_task(tid, cid, task["id"], actor_id="pos_worker")
        workforce_work_service.start_task(tid, cid, task["id"], actor_id="pos_worker")
        workforce_work_service.submit_task(tid, cid, task["id"], deliverable={"ok": True}, actor_id="pos_worker")
        with pytest.raises(ValueError, match="verification_report_id"):
            workforce_work_service.verify_task(
                tid, cid, task["id"], decision="APPROVED", verifier_id="pos_lead"
            )

    def test_04_sop_model_step_refuses_synthesised_stub(self):
        with pytest.raises(SOPStepExecutionError, match="MODEL"):
            SOPExecutor._execute_step_action(
                tenant_id="tnt_10b_sop",
                company_id="cmp_10b_sop",
                executor_id="agt_1",
                step={"step_type": SOPStepType.MODEL.value, "name": "Draft"},
                resolved_inputs={"prompt": "Write memo"},
            )

    def test_05_approval_quorum_rejects_duplicate_approver_and_wrong_role(self):
        tid = f"tnt_10b_ap_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_ap_{uuid.uuid4().hex[:6]}"
        _seed_scope(tid, cid)
        req = approvals_manager.create_approval_request(
            tenant_id=tid,
            company_id=cid,
            action_id=f"act_{uuid.uuid4().hex[:8]}",
            action_class=ActionClass.COMMIT_SPEND.value,
            requester_id="agt_req",
            maker_id="agt_req",
            payload={"amount": 5000},
            approver_role="CFO",
            quorum_required=2,
        )
        with pytest.raises(ValueError, match="role"):
            approvals_manager.approve(
                req["approval_id"], tid, cid, approver_id="mgr_1", approver_role="MANAGER"
            )
        approvals_manager.approve(
            req["approval_id"], tid, cid, approver_id="cfo_1", approver_role="CFO"
        )
        with pytest.raises(ValueError, match="already approved"):
            approvals_manager.approve(
                req["approval_id"], tid, cid, approver_id="cfo_1", approver_role="CFO"
            )


class TestFix004OriginVaultRotation:
    """fix-004: Re-storing / rotating an origin credential must supersede older ciphertext rows."""

    def test_01_restoring_credential_with_new_key_injects_latest_value(self):
        tid = f"tnt_10b_vlt_{uuid.uuid4().hex[:6]}"
        cid = f"cmp_10b_vlt_{uuid.uuid4().hex[:6]}"
        vault_k1 = OriginBoundSecretVault(master_key="old_master_key_for_step10b_test_0001")
        vault_k1.store_credential(
            tenant_id=tid,
            company_id=cid,
            name="gh_pat",
            origin="https://github.com:443",
            secret="ghp_old_secret_value_11111",
            secret_type=SecretType.API_KEY,
            privilege_level=PrivilegeLevel.STANDARD,
        )
        # Key rotates and updated credential is stored under same name
        vault_k2 = OriginBoundSecretVault(master_key="new_master_key_for_step10b_test_0002")
        vault_k2.store_credential(
            tenant_id=tid,
            company_id=cid,
            name="gh_pat",
            origin="https://github.com:443",
            secret="ghp_new_secret_value_22222",
            secret_type=SecretType.API_KEY,
            privilege_level=PrivilegeLevel.STANDARD,
        )
        _, injected = vault_k2.inject_credential(
            tenant_id=tid,
            company_id=cid,
            name="gh_pat",
            target_url="https://github.com:443/user",
        )
        assert injected == "ghp_new_secret_value_22222"


class TestFix005Step7DirectExecution:
    """fix-005: Direct python3 execution of Step 7 scenario & red-team scripts without PYTHONPATH."""

    def test_01_step7_scripts_execute_without_external_pythonpath(self):
        clean_env = dict(os.environ)
        clean_env.pop("PYTHONPATH", None)
        clean_env["ZONATA_TEST_MODE"] = "1"
        res = subprocess.run(
            [sys.executable, "scripts/step7_redteam.py"],
            env=clean_env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, f"stderr: {res.stderr}\nstdout: {res.stdout}"
