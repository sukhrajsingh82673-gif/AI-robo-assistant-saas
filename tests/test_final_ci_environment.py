"""Regression test for the CI-authoritative Full-suite environment (fix-050)."""

from __future__ import annotations

import pathlib
import re
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci-final.yml"


class FullSuiteEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        match = re.search(
            r"^  full-suite:\n(?P<body>(?:    .*\n|\n)+)", self.text, re.MULTILINE
        )
        self.assertIsNotNone(match, "full-suite job is missing from ci-final.yml")
        self.job = match.group("body")

    def test_01_checkout_fetches_baseline_history_and_tags(self):
        self.assertRegex(
            self.job,
            r"uses:\s*actions/checkout@v4\s*\n\s*with:\s*\n\s*fetch-depth:\s*0",
            "Full suite must fetch full history so step10-baseline tag diffs resolve",
        )

    def test_02_node_is_pinned_and_js_dependencies_are_installed(self):
        self.assertRegex(self.job, r"node-version:\s*['\"]?24\.15\.0['\"]?")
        self.assertIn("npm ci", self.job)
        self.assertIn("Install pinned JS test dependencies", self.job)

    def test_03_timeout_covers_python_and_js_suite(self):
        match = re.search(r"timeout-minutes:\s*(\d+)", self.job)
        self.assertIsNotNone(match)
        self.assertGreaterEqual(int(match.group(1)), 75)


if __name__ == "__main__":
    unittest.main()
