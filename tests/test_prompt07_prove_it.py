"""Prompt 07 — Prove-It Evidence & Integrity Tests.

Validates that:
  - ``docs/reports/PROVE_IT.md`` exists, stays honest (``NOT_READY``,
    ``go_emitted: false``), and leaks zero secrets/tokens.
  - Prior local SQLite dry-run is preserved under
    ``evidence/prove-it/local-dry-run/`` and clearly labeled ``LOCAL_DRY_RUN``
    (never mislabeled as staging evidence).
  - Archived local JSON logs contain zero secret patterns.
"""

from __future__ import annotations

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "reports" / "PROVE_IT.md"
DRY_RUN = ROOT / "evidence" / "prove-it" / "local-dry-run"

_SECRET_PAT = re.compile(r"\b(?:ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,})\b")


class TestPrompt07ProveIt(unittest.TestCase):
    def test_01_staging_preflight_report_honest_and_secret_free(self) -> None:
        self.assertTrue(REPORT.exists(), "Missing docs/reports/PROVE_IT.md")
        txt = REPORT.read_text(encoding="utf-8")
        self.assertIn("NOT_READY", txt)
        self.assertIn("go_emitted: false", txt)
        self.assertIn("fa6ffcb", txt)
        self.assertIn("ui-redesign", txt)
        self.assertIn("NOT_RUN", txt)
        self.assertIsNone(_SECRET_PAT.search(txt), "Secret pattern found in PROVE_IT.md")

    def test_02_local_dry_run_archived_and_labeled(self) -> None:
        dry_report = DRY_RUN / "LOCAL_DRY_RUN_PROVE_IT.md"
        self.assertTrue(dry_report.exists(), "Archived local dry-run report missing")
        self.assertTrue((DRY_RUN / "run1_PROVE_IT.md").exists())
        self.assertTrue((DRY_RUN / "run2_PROVE_IT.md").exists())
        dry_txt = dry_report.read_text(encoding="utf-8")
        self.assertIn("LOCAL_DRY_RUN", dry_txt)
        self.assertIn("NOT STAGING EVIDENCE", dry_txt)
        self.assertIsNone(_SECRET_PAT.search(dry_txt), "Secret pattern found in dry-run report")

        for sid in ("s1_hotel", "s2_hospital", "s3_food_exporter", "s1_hotel_rerun"):
            stp = DRY_RUN / sid / "steps.json"
            self.assertTrue(stp.exists(), f"Missing {stp}")
            raw_steps = stp.read_text(encoding="utf-8")
            self.assertIsNone(_SECRET_PAT.search(raw_steps), f"Secret pattern found in {stp}")

        ct = json.loads((DRY_RUN / "cross_tenant.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(ct), 6)
        self.assertTrue(all(c["isolated"] for c in ct), ct)


if __name__ == "__main__":
    unittest.main()
