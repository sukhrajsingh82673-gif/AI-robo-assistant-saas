"""Step 11 Phase 6 Acceptance Suite — Self-improvement and governed releases.

Proves: EVOLUTION_ENABLED stays off by default; a seeded failure reaches a
proposal only through the governed pipeline (never a hot edit); evaluation /
gate / authority code cannot be changed by the loop; reverse engineering is
refused; versioning is MAJOR.MINOR.PATCH; governance changes need two distinct
humans; and a regressing release auto-rolls-back.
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
os.environ.setdefault("KMS_MASTER_KEY", "step11-p6-test-master-key-32-bytes!!")


def _safety():
    from core.evolution.safety import EvolutionSafetyEngine

    engine = EvolutionSafetyEngine()
    engine._global_kill_switch = False
    engine._company_kill_switches = {}
    return engine


def _manager():
    from core.evolution.release_manager import ReleaseManager

    return ReleaseManager(safety_engine=_safety())


class Step11Phase6Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.db import db

        db.verify_readiness()

    def _enabled(self):
        return mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "true"})

    def test_01_evolution_is_off_by_default(self):
        from core.evolution.safety import EvolutionSuspendedError

        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "false"}):
            manager = _manager()
            with self.assertRaises(EvolutionSuspendedError):
                manager.propose_from_failure(
                    "tnt_p6",
                    "agent:self_improvement",
                    {"component": "core/agents/planner.py", "symptom": "planner drops tasks"},
                )

    def test_02_seeded_failure_goes_through_pipeline_not_hot_edit(self):
        with self._enabled():
            manager = _manager()
            failure = {
                "failure_id": f"F-{uuid.uuid4().hex[:8]}",
                "component": "core/agents/planner.py",
                "symptom": "planner drops queued tasks",
                "error": "KeyError: task",
            }
            result = manager.propose_from_failure("tnt_p6", "agent:self_improvement", failure)
            self.assertEqual(result["status"], "DUAL_CONTROL")
            self.assertEqual(result["stage"], "DUAL_CONTROL")
            self.assertEqual(result["version"], "0.0.1")
            proposal = result["proposal"]
            self.assertTrue(proposal["static_analysis_passed"])
            self.assertTrue(proposal["security_scan_clean"])
            self.assertTrue(proposal["simulation_passed"])
            self.assertTrue(proposal["ready_for_owner_signoff"])
            self.assertEqual(manager.list_releases(status="ACTIVE"), [])

            second = manager.propose_from_failure("tnt_p6", "agent:self_improvement", failure)
            self.assertEqual(second["version"], "0.0.2")

    def test_03_refuses_forbidden_targets_and_reverse_engineering(self):
        from core.evolution.release_manager import ForbiddenSelfModificationError

        with self._enabled():
            manager = _manager()
            forbidden = [
                "core/evals/golden_set.py",
                "core/gates/launch_gate.py",
                "core/authority/abac.py",
                "core/readiness/launch_gate.py",
                "core/evolution/release_manager.py",
                "migrations/pg/0043_step11_p6_evolution_releases.sql",
            ]
            for component in forbidden:
                with self.assertRaises(ForbiddenSelfModificationError, msg=component):
                    manager.propose_from_failure(
                        "tnt_p6",
                        "agent:self_improvement",
                        {"component": component, "symptom": "tune the gate"},
                    )
            with self.assertRaises(ForbiddenSelfModificationError):
                manager.propose_from_failure(
                    "tnt_p6",
                    "agent:self_improvement",
                    {
                        "component": "core/agents/planner.py",
                        "symptom": "decompile vendor binary to copy the planner",
                    },
                )

    def test_04_governance_requires_two_distinct_humans(self):
        with self._enabled():
            manager = _manager()
            governance = manager.propose_from_failure(
                "tnt_p6",
                "agent:self_improvement",
                {"component": "core/approvals.py", "symptom": "approval deadlock"},
            )
            self.assertTrue(governance["requires_dual_human_control"])
            one = {"user_id": "owner-1"}
            denied = manager.activate_with_human_authority(governance["release_id"], one)
            self.assertFalse(denied["success"])
            self.assertIn("DUAL_CONTROL_VIOLATION", denied["error"])
            ok = manager.activate_with_human_authority(governance["release_id"], one, {"user_id": "owner-2"})
            self.assertTrue(ok["success"])
            self.assertEqual(manager.get_release(governance["release_id"])["status"], "ACTIVE")

            normal = manager.propose_from_failure(
                "tnt_p6",
                "agent:self_improvement",
                {"component": "core/agents/planner.py", "symptom": "slow planner"},
            )
            self.assertFalse(normal["requires_dual_human_control"])
            self.assertTrue(manager.activate_with_human_authority(normal["release_id"], one)["success"])

    def test_05_regressing_release_auto_rolls_back(self):
        with self._enabled():
            manager = _manager()
            release = manager.propose_from_failure(
                "tnt_p6",
                "agent:self_improvement",
                {"component": "core/agents/planner.py", "symptom": "regression seed"},
            )
            manager.activate_with_human_authority(release["release_id"], {"user_id": "owner-1"})
            rolled = manager.evaluate_release(
                release["release_id"],
                {"error_rate": 0.01, "eval_score": 0.90, "p95_latency_ms": 100.0},
                {"error_rate": 0.05, "eval_score": 0.80, "p95_latency_ms": 150.0},
            )
            self.assertEqual(rolled["status"], "ROLLED_BACK")
            self.assertTrue(rolled["reasons"])
            self.assertEqual(manager.get_release(release["release_id"])["status"], "ROLLED_BACK")

            healthy = manager.propose_from_failure(
                "tnt_p6",
                "agent:self_improvement",
                {"component": "core/agents/planner.py", "symptom": "healthy seed"},
            )
            manager.activate_with_human_authority(healthy["release_id"], {"user_id": "owner-1"})
            kept = manager.evaluate_release(
                healthy["release_id"],
                {"error_rate": 0.01, "eval_score": 0.90, "p95_latency_ms": 100.0},
                {"error_rate": 0.0, "eval_score": 0.95, "p95_latency_ms": 90.0},
            )
            self.assertEqual(kept["status"], "ACTIVE")

    def test_06_loop_routes_failures_but_never_activates(self):
        from core.evolution.loop import SelfImprovementLoop

        with self._enabled():
            component = f"core/agents/planner_{uuid.uuid4().hex[:6]}.py"
            loop = SelfImprovementLoop(manager=_manager(), tenant_id="tnt_p6")
            tick = loop.tick(
                [
                    {"failure_id": "F-OK", "component": component, "symptom": "drops tasks"},
                    {"failure_id": "F-NO", "component": "core/evals/golden_set.py", "symptom": "tune eval"},
                ]
            )
            self.assertEqual(tick["status"], "OK")
            self.assertEqual(tick["proposed"], 1)
            self.assertEqual(tick["refused"], 1)
            self.assertEqual(loop.manager.list_releases(component=component, status="ACTIVE"), [])
            pending = [r for r in loop.manager.list_releases(component=component) if r["status"] == "DUAL_CONTROL"]
            self.assertEqual(len(pending), 1)

        with mock.patch.dict(os.environ, {"EVOLUTION_ENABLED": "false"}):
            suspended = SelfImprovementLoop(manager=_manager(), tenant_id="tnt_p6").tick(
                [{"failure_id": "F-X", "component": "core/agents/planner.py", "symptom": "x"}]
            )
            self.assertEqual(suspended["status"], "SUSPENDED")


if __name__ == "__main__":
    unittest.main()
