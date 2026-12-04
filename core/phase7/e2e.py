"""Phase 7 end-to-end proof: one company completes the full operating loop.

This is a deterministic, self-contained run (SQLite or PostgreSQL) that exercises
goal execution, idempotent payments, the owner cockpit, the autonomy ladder and
the evolution safety default, then records the launch-gate status. It returns a
structured report; it never claims external gates it cannot run.
"""

from __future__ import annotations

import os
import pathlib
import uuid
from typing import Any, Dict

from core.cockpit import OwnerCockpit
from core.goals import OwnerGoalEngine, PaymentGuard
from core.autonomy_ladder import AutonomyLadder, AutonomyViolationError
from core.readiness.launch_gate import evaluate_launch_gate


def _repo_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parents[2]


def run_e2e(
    tenant_id: str = "tnt_p7_e2e",
    company_id: str = "cmp_p7_e2e",
    repo_root: str | None = None,
) -> Dict[str, Any]:
    checks: Dict[str, Any] = {}

    engine = OwnerGoalEngine(tenant_id, company_id)
    goal = engine.create_goal(
        title="Run a full operating month",
        objective="Execute the owner's plan end to end",
        metric="revenue",
        target_value=10000.0,
        autonomy_level="A3",
    )
    plan = engine.plan_goal(
        goal["goal_id"],
        [
            {"title": "Plan the month", "task_type": "ops.plan"},
            {"title": "Execute the month", "task_type": "ops.execute"},
        ],
    )
    execution = engine.execute_plan(plan["plan_id"])
    variance = engine.record_variance(goal["goal_id"], actual_value=12000.0)
    checks["goal_execution_completed"] = execution["status"] == "COMPLETED"
    checks["variance_met"] = variance["status"] == "MET" and abs(variance["variance_abs"] - 2000.0) < 1e-6

    guard = PaymentGuard(tenant_id, company_id)
    first = guard.submit_payment("vendor-e2e", "INV-E2E-1", 3000.0, "USD", idempotency_key="e2e-once")
    replay = guard.submit_payment("vendor-e2e", "INV-E2E-1", 3000.0, "USD", idempotency_key="e2e-once")
    checks["payment_created"] = first["status"] == "CREATED"
    checks["duplicate_payment_blocked"] = replay["status"] == "DUPLICATE_BLOCKED" and len(guard.list_payments()) == 1

    cockpit = OwnerCockpit(tenant_id, company_id)
    snapshot = cockpit.build_snapshot(
        ledger_entries=[
            {"type": "inflow", "category": "revenue", "amount": 12000.0},
            {"type": "outflow", "category": "payroll", "amount": 5000.0},
        ],
        days=30,
    )
    checks["cockpit_cash"] = abs(snapshot["cash"] - 7000.0) < 1e-6
    checks["cockpit_profit"] = abs(snapshot["profit"] - 7000.0) < 1e-6
    checks["cockpit_forecast"] = abs(snapshot["forecast_next_30d"] - 7000.0) < 1e-6

    employee_id = f"emp_e2e_{uuid.uuid4().hex[:6]}"
    ladder = AutonomyLadder()
    evidence = {
        "successful_runs": 25,
        "days_observed": 20,
        "incidents": 0,
        "policy_violations": 0,
        "owner_signoff": True,
    }
    ladder.promote(tenant_id, employee_id, "A1", evidence, authorized_by="owner@acme")
    checks["autonomy_promoted"] = ladder.current(tenant_id, employee_id) == "A1"
    try:
        ladder.verify_action(employee_id, "invoice.pay", is_mutating=True, spend_usd=10.0)
        checks["autonomy_enforced"] = False
    except AutonomyViolationError:
        checks["autonomy_enforced"] = True

    evolution_disabled = False
    if os.environ.get("EVOLUTION_ENABLED", "false").strip().lower() not in ("1", "true", "yes", "on"):
        from core.evolution.release_manager import ReleaseManager
        from core.evolution.safety import EvolutionSuspendedError

        try:
            ReleaseManager().propose_from_failure(
                tenant_id,
                "agent:e2e",
                {"component": "core/agents/planner.py", "symptom": "e2e probe"},
            )
        except EvolutionSuspendedError:
            evolution_disabled = True
    checks["evolution_off_by_default"] = evolution_disabled

    launch = evaluate_launch_gate(pathlib.Path(repo_root or _repo_root()))
    checks["launch_gate_evaluated"] = launch["status"] in ("READY_FOR_OWNER_GO_DECISION", "NOT_READY")

    internal = all(value for key, value in checks.items() if key != "launch_gate_evaluated")
    external_gates = {
        "seven_day_soak": "NOT_RUN (short harness only; run scripts/step11_p7_soak.py --duration-hours 168)",
        "independent_pentest": "NOT_RUN (external human test required)",
        "pilot": "NOT_RUN (human go decision required)",
        "owner_fix_signatures": "PENDING (owner signs fix requests)",
    }
    return {
        "status": "PASS" if internal and checks["launch_gate_evaluated"] else "FAIL",
        "tenant_id": tenant_id,
        "company_id": company_id,
        "checks": checks,
        "launch_gate_status": launch["status"],
        "launch_blockers": launch["blockers"],
        "external_gates": external_gates,
    }
