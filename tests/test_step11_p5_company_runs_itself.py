"""Step 11 Phase 5 Acceptance Suite — The company runs itself.

Covers: owner goal -> persisted plan -> execution -> variance, missing-evidence
stops a workflow, idempotent payments (no duplicate side effects), the A0-A4
autonomy ladder with human-only promotion and immediate demotion, and the owner
cockpit snapshot. Includes a three-company simulation.
"""

from __future__ import annotations

import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ZONATA_TEST_MODE", "1")
os.environ.setdefault("ZONATA_DB_DIALECT", "sqlite")
os.environ.setdefault("KMS_MASTER_KEY", "step11-p5-test-master-key-32-bytes!!")


def _ids(suffix: str):
    return f"tnt_p5_{suffix}_{uuid.uuid4().hex[:8]}", f"cmp_p5_{suffix}_{uuid.uuid4().hex[:8]}"


GOOD_EVIDENCE = {
    "successful_runs": 25,
    "days_observed": 20,
    "incidents": 0,
    "policy_violations": 0,
    "owner_signoff": True,
}


class Step11Phase5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.db import db

        db.verify_readiness()

    def test_01_goal_plan_execution_variance_and_three_company_simulation(self):
        from core.goals import OwnerGoalEngine, PaymentGuard

        seen = set()
        for idx in range(3):
            tenant_id, company_id = _ids(f"sim{idx}")
            engine = OwnerGoalEngine(tenant_id, company_id)
            goal = engine.create_goal(
                title=f"Grow revenue company {idx}",
                objective="Increase monthly recurring revenue",
                metric="revenue",
                target_value=10000.0,
                autonomy_level="A3",
            )
            plan = engine.plan_goal(
                goal["goal_id"],
                [
                    {"title": "Build pipeline", "task_type": "sales.pipeline"},
                    {"title": "Close deals", "task_type": "sales.close"},
                ],
            )
            self.assertEqual(len(plan["tasks"]), 2)
            result = engine.execute_plan(plan["plan_id"])
            self.assertEqual(result["status"], "COMPLETED", result)
            self.assertEqual(result["completed_tasks"], 2)

            variance = engine.record_variance(goal["goal_id"], actual_value=11500.0, detail={"period": "month-1"})
            self.assertEqual(variance["status"], "MET")
            self.assertAlmostEqual(variance["variance_abs"], 1500.0)
            self.assertAlmostEqual(variance["variance_pct"], 0.15)

            guard = PaymentGuard(tenant_id, company_id)
            first = guard.submit_payment("vendor-acme", "INV-001", 2500.0, "USD", idempotency_key="pay-once")
            self.assertEqual(first["status"], "CREATED")
            replay = guard.submit_payment("vendor-acme", "INV-001", 2500.0, "USD", idempotency_key="pay-once")
            self.assertEqual(replay["status"], "DUPLICATE_BLOCKED")
            natural = guard.submit_payment("vendor-acme", "INV-001", 2500.0, "USD", idempotency_key="different-key")
            self.assertEqual(natural["status"], "DUPLICATE_BLOCKED")
            self.assertEqual(len(guard.list_payments()), 1)

            seen.add((tenant_id, company_id))
        self.assertEqual(len(seen), 3)

    def test_02_missing_evidence_stops_the_workflow(self):
        from core.goals import OwnerGoalEngine

        tenant_id, company_id = _ids("evidence")
        engine = OwnerGoalEngine(tenant_id, company_id)
        goal = engine.create_goal(title="Pay quarterly tax", target_value=5000.0)
        plan = engine.plan_goal(
            goal["goal_id"],
            [
                {"title": "Collect tax documents", "requires_evidence": True},
                {"title": "File return", "task_type": "tax.file"},
            ],
        )
        result = engine.execute_plan(plan["plan_id"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("evidence", result["reason"].lower())
        tasks = engine.list_tasks(plan["plan_id"])
        self.assertEqual(tasks[0]["status"], "BLOCKED")
        self.assertEqual(tasks[1]["status"], "PENDING")
        self.assertEqual(engine.get_goal(goal["goal_id"])["status"], "BLOCKED")

    def test_03_autonomy_ladder_human_promotion_enforcement_and_demotion(self):
        from core.autonomy_ladder import AutonomyLadder, AutonomyLadderError, AutonomyViolationError

        tenant_id, _ = _ids("ladder")
        employee = f"emp_{uuid.uuid4().hex[:8]}"
        ladder = AutonomyLadder()

        self.assertEqual(ladder.current(tenant_id, employee), "A0")
        with self.assertRaises(AutonomyLadderError):
            ladder.promote(tenant_id, employee, "A1", GOOD_EVIDENCE, authorized_by=employee)
        with self.assertRaises(AutonomyLadderError):
            ladder.promote(
                tenant_id,
                employee,
                "A1",
                {**GOOD_EVIDENCE, "owner_signoff": False},
                authorized_by="owner@acme",
            )
        with self.assertRaises(AutonomyLadderError):
            ladder.promote(tenant_id, employee, "A3", GOOD_EVIDENCE, authorized_by="owner@acme")

        for level in ("A1", "A2", "A3"):
            res = ladder.promote(tenant_id, employee, level, GOOD_EVIDENCE, authorized_by="owner@acme")
            self.assertEqual(res["status"], "PROMOTED")
        self.assertEqual(ladder.current(tenant_id, employee), "A3")

        self.assertTrue(ladder.verify_action(employee, "invoice.pay", is_mutating=True, spend_usd=100.0))
        with self.assertRaises(AutonomyViolationError):
            ladder.verify_action(employee, "invoice.pay", is_mutating=True, spend_usd=900.0)

        demoted = ladder.demote(tenant_id, employee, "A1", reason="incident INC-1", authorized_by="owner@acme")
        self.assertEqual(demoted["status"], "DEMOTED")
        self.assertEqual(ladder.current(tenant_id, employee), "A1")
        with self.assertRaises(AutonomyViolationError):
            ladder.verify_action(employee, "invoice.pay", is_mutating=True, spend_usd=10.0)
        self.assertEqual(len(ladder.history(tenant_id, employee)), 4)

    def test_04_owner_cockpit_measured_numbers_risks_and_decisions(self):
        from core.cockpit import OwnerCockpit
        from core.goals import OwnerGoalEngine

        tenant_id, company_id = _ids("cockpit")
        engine = OwnerGoalEngine(tenant_id, company_id)
        goal = engine.create_goal(title="Renew key accounts", target_value=3.0)
        plan = engine.plan_goal(
            goal["goal_id"],
            [
                {"title": "Verify renewal evidence", "requires_evidence": True},
                {"title": "Send renewals"},
            ],
        )
        engine.execute_plan(plan["plan_id"])

        cockpit = OwnerCockpit(tenant_id, company_id)
        snapshot = cockpit.build_snapshot(
            ledger_entries=[
                {"type": "inflow", "category": "revenue", "amount": 20000.0},
                {"type": "outflow", "category": "payroll", "amount": 8000.0},
            ],
            days=30,
        )
        self.assertAlmostEqual(snapshot["cash"], 12000.0)
        self.assertAlmostEqual(snapshot["profit"], 12000.0)
        self.assertAlmostEqual(snapshot["forecast_next_30d"], 12000.0)
        self.assertEqual(snapshot["kpis"]["blocked_tasks"], 1)
        self.assertTrue(any(r["type"] == "EVIDENCE_BLOCKED_TASK" for r in snapshot["risks"]))
        self.assertTrue(any(d["goal_id"] == goal["goal_id"] for d in snapshot["decisions"]))
        self.assertEqual(cockpit.latest_snapshot()["snapshot_id"], snapshot["snapshot_id"])

        other_tenant, other_company = _ids("cockpit-other")
        self.assertIsNone(OwnerCockpit(other_tenant, other_company).latest_snapshot())


if __name__ == "__main__":
    unittest.main()
