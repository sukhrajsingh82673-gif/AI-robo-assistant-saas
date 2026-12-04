"""Step 11 Phase 7 Acceptance Suite — Prove it.

Runs the end-to-end company loop, a short honest soak sample, and the launch
gate. External gates (7-day soak, pentest, pilot, owner signatures) must be
reported as NOT_RUN/PENDING, never overclaimed.
"""

from __future__ import annotations

import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ZONATA_TEST_MODE", "1")
os.environ.setdefault("ZONATA_DB_DIALECT", "sqlite")
os.environ.setdefault("KMS_MASTER_KEY", "step11-p7-test-master-key-32-bytes!!")


class Step11Phase7Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.db import db

        db.verify_readiness()

    def test_01_end_to_end_company_loop_passes(self):
        from core.phase7.e2e import run_e2e

        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "false"}):
            report = run_e2e(
                tenant_id=f"tnt_p7_{uuid.uuid4().hex[:8]}",
                company_id=f"cmp_p7_{uuid.uuid4().hex[:8]}",
            )
        self.assertEqual(report["status"], "PASS", report)
        for name, passed in report["checks"].items():
            self.assertTrue(passed, f"{name} failed: {report}")
        self.assertIn(report["launch_gate_status"], ("NOT_READY", "READY_FOR_OWNER_GO_DECISION"))
        self.assertEqual(len(report["external_gates"]), 4)

    def test_02_short_soak_is_reported_honestly(self):
        from core.phase7.soak import run_soak

        report = run_soak(duration_hours=0.0002, interval_seconds=0.01)
        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["mode"], "SHORT_SAMPLE")
        self.assertFalse(report["full_7_day_completed"])
        self.assertGreater(report["observed_duration_seconds"], 0)
        self.assertGreaterEqual(report["cycles"], 1)
        self.assertEqual(report["errors"], 0)

    def test_03_launch_gate_is_not_ready_and_owner_controlled(self):
        from core.phase7.launch_report import build_launch_report

        report = build_launch_report()
        result = report["result"]
        self.assertEqual(result["status"], "NOT_READY")
        self.assertTrue(result["owner_decision_required"])
        self.assertFalse(result["go_emitted"])
        self.assertTrue(result["checks"])
        self.assertTrue(result["blockers"])
        self.assertIn("NOT_READY", report["markdown"])

    def test_04_external_gates_are_not_overclaimed(self):
        from core.phase7.e2e import run_e2e

        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "false"}):
            report = run_e2e(
                tenant_id=f"tnt_p7_{uuid.uuid4().hex[:8]}",
                company_id=f"cmp_p7_{uuid.uuid4().hex[:8]}",
            )
        gates = report["external_gates"]
        self.assertTrue(gates["seven_day_soak"].startswith("NOT_RUN"))
        self.assertTrue(gates["independent_pentest"].startswith("NOT_RUN"))
        self.assertTrue(gates["pilot"].startswith("NOT_RUN"))
        self.assertTrue(gates["owner_fix_signatures"].startswith("PENDING"))


if __name__ == "__main__":
    unittest.main()
