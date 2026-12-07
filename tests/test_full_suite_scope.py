"""Regression test for Full-suite scope and Docker-stack gating (fix-051)."""

from __future__ import annotations

import pathlib
import unittest

import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class FullSuiteScopeTests(unittest.TestCase):
    def test_01_full_suite_installs_python_dotenv(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "ci-final.yml").read_text(encoding="utf-8")
        full_suite = workflow.split("  full-suite:", 1)[1]
        self.assertIn("python-dotenv==1.2.4", full_suite)

    def test_02_docker_integration_suites_require_a_live_stack(self):
        for rel in (
            "tests/test_docker_staging_qualification.py",
            "tests/test_postgresql_wal_pitr_drill.py",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("def docker_stack_is_running()", text, rel)
            self.assertIn("@unittest.skipUnless(docker_stack_is_running()", text, rel)

    def test_03_migrate_service_has_limits_and_healthcheck(self):
        compose = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
        migrate = compose["services"]["zonata-migrate"]
        self.assertIn("healthcheck", migrate)
        self.assertIn("resources", migrate["deploy"])
        self.assertIn("limits", migrate["deploy"]["resources"])
        self.assertIn("reservations", migrate["deploy"]["resources"])


if __name__ == "__main__":
    unittest.main()
