"""Final Phase 8 — one governed self-improvement run per day."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.db import configure_isolated_test_db, db
from core.evolution.daily import DailySelfImprovement
from core.evolution.loop import SelfImprovementLoop
from core.evolution.release_manager import ReleaseManager
from core.evolution.safety import EvolutionSafetyEngine

_ORIG = None
_TMP = None


def setUpModule():
    global _ORIG, _TMP
    _ORIG = db.db_path
    _TMP = tempfile.TemporaryDirectory()
    configure_isolated_test_db(os.path.join(_TMP.name, "p8_daily.db"))


def tearDownModule():
    global _ORIG, _TMP
    if _ORIG:
        db.set_db_path(_ORIG)
        os.environ["ZONATA_DB_PATH"] = _ORIG
    if _TMP:
        _TMP.cleanup()


def _engine():
    safety = EvolutionSafetyEngine()
    safety._global_kill_switch = False
    safety._company_kill_switches = {}
    return safety


def _daily():
    loop = SelfImprovementLoop(manager=ReleaseManager(safety_engine=_engine()))
    return DailySelfImprovement(loop=loop)


class DailyRunTest(unittest.TestCase):
    def test_governed_proposal_and_same_day_idempotency(self):
        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "true"}):
            daily = _daily()
            first = daily.run(
                [{"failure_id": "f1", "component": "core/agents/planner.py", "symptom": "drops tasks"}],
                now=1_800_000_000.0,
            )
            self.assertEqual(first["status"], "OK")
            self.assertEqual(first["proposed"], 1)
            second = daily.run([], now=1_800_000_100.0)
            self.assertEqual(second["status"], "ALREADY_RUN")

    def test_protected_gate_file_is_refused(self):
        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "true"}):
            daily = _daily()
            result = daily.run(
                [{"failure_id": "f2", "component": "core/readiness/launch_gate.py", "symptom": "gate"}],
                now=1_800_100_000.0,
            )
            self.assertEqual(result["status"], "OK")
            self.assertEqual(result["proposed"], 0)
            self.assertEqual(result["refused"], 1)
            self.assertEqual(result["proposals"][0]["loop_status"], "REFUSED")

    def test_daily_run_never_activates(self):
        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "true"}):
            daily = _daily()
            result = daily.run(
                [{"failure_id": "f3", "component": "core/agents/planner.py", "symptom": "slow"}],
                now=1_800_200_000.0,
            )
            self.assertTrue(all(p.get("loop_status") != "ACTIVATED" for p in result["proposals"]))


if __name__ == "__main__":
    unittest.main()
