"""ZONATA Step 9 — AI CEO Durable Operating Loop, Workforce & Traced Reporting.

Invariants:
- 9 executive roles (CEO..CLO) and 13 departments are pure configuration (combine, split, disable).
- An AI employee is NOT a model and NOT an agent.
- Every number inside a CEO report MUST cite a backing ``record_id`` (no invented metrics).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Set

DEFAULT_EXECUTIVE_ROLES = ("CEO", "CFO", "COO", "CTO", "CMO", "CRO", "CHRO", "CISO", "CLO")

DEFAULT_DEPARTMENTS = (
    "strategy_office", "finance", "sales", "marketing", "customer_success",
    "product_and_research", "engineering_it", "operations_supply_chain",
    "procurement", "hr_ai_workforce", "legal_compliance", "security_risk", "data_analytics",
)

CEO_LOOP_STAGES = (
    "state", "analysis", "strategy", "owner_policy_check",
    "department_objectives", "missions", "execution", "verification", "report", "adjust",
)


@dataclass
class AIEmployeeRecord:
    employee_id: str
    tenant_id: str
    department: str
    role: str
    job_description: str
    model_policy: str
    agent_ids: List[str] = field(default_factory=list)
    tool_ids: Set[str] = field(default_factory=set)
    memory_scope: str = "department"
    version: int = 1
    lifecycle_state: str = "ACTIVE"


@dataclass(frozen=True)
class TracedMetric:
    name: str
    value: float
    record_id: str
    verified: bool


@dataclass
class CEOReport:
    tenant_id: str
    plan_id: str
    departments_covered: List[str]
    metrics: List[TracedMetric]


def build_verified_ceo_report(
    *,
    tenant_id: str,
    plan_id: str,
    departments_covered: List[str],
    metrics: List[TracedMetric],
) -> CEOReport:
    """Rejects any metric missing a backing record_id or marked unverified."""
    if len(departments_covered) < 1:
        raise ValueError("CEO report must cover at least one department")
    for m in metrics:
        if not (m.record_id or "").strip():
            raise ValueError(f"Metric '{m.name}' lacks a backing record_id")
        if not m.verified:
            raise ValueError(f"Metric '{m.name}' is unverified and cannot be reported as outcome")
    return CEOReport(
        tenant_id=tenant_id,
        plan_id=plan_id,
        departments_covered=list(departments_covered),
        metrics=list(metrics),
    )
