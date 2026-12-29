"""Step 9 tests: 9 exec roles, 13 depts, employee != model != agent, traced CEO report numbers."""

from __future__ import annotations

import pytest

from core.ceo_brain.operating_loop import (
    CEO_LOOP_STAGES,
    DEFAULT_DEPARTMENTS,
    DEFAULT_EXECUTIVE_ROLES,
    AIEmployeeRecord,
    TracedMetric,
    build_verified_ceo_report,
)


def test_workforce_roles_departments_and_traced_reports() -> None:
    assert len(DEFAULT_EXECUTIVE_ROLES) == 9
    assert len(DEFAULT_DEPARTMENTS) == 13
    assert len(CEO_LOOP_STAGES) == 10

    emp = AIEmployeeRecord(
        employee_id="emp_fin_1", tenant_id="t1", department="finance", role="CFO",
        job_description="Reconcile ledgers", model_policy="private_only",
        agent_ids=["agt_recon_1"], tool_ids={"ledger_read"},
    )
    assert emp.employee_id not in emp.agent_ids and emp.employee_id != emp.model_policy

    # Unbacked or unverified numbers are rejected
    with pytest.raises(ValueError, match="record_id"):
        build_verified_ceo_report(
            tenant_id="t1", plan_id="p1", departments_covered=["finance", "sales"],
            metrics=[TracedMetric("revenue", 1000.0, "", True)],
        )
    with pytest.raises(ValueError, match="unverified"):
        build_verified_ceo_report(
            tenant_id="t1", plan_id="p1", departments_covered=["finance", "sales"],
            metrics=[TracedMetric("revenue", 1000.0, "inv_1", False)],
        )

    rep = build_verified_ceo_report(
        tenant_id="t1", plan_id="p1", departments_covered=["finance", "sales"],
        metrics=[
            TracedMetric("verified_revenue_usd", 12500.0, "pay_evt_101", True),
            TracedMetric("qualified_leads", 14.0, "crm_batch_9", True),
        ],
    )
    assert len(rep.departments_covered) == 2 and len(rep.metrics) == 2
