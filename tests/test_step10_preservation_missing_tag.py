#!/usr/bin/env python3
"""Failing-first regression test: missing baseline tag must return UNVERIFIED (checked=0), never PASS."""

from __future__ import annotations

import json
import pathlib
import tempfile

import yaml

from core.evolution.preservation import PreservationEngine
from core.readiness.preservation import verify_step10_git_diff

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_step10_verify_git_diff_returns_unverified_when_baseline_tag_missing():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "security" / "fix_requests").mkdir(parents=True)
        (root / "security" / "protected_paths_step10.yaml").write_text(
            yaml.safe_dump(
                {
                    "baseline_tag": "nonexistent-step10-baseline-tag-xyz",
                    "protected_directories": ["core/"],
                    "allowed_step10_paths": [],
                    "enforcement": {"require_signed_fix_request_for_protected": False},
                }
            ),
            encoding="utf-8",
        )
        res = verify_step10_git_diff(
            repo_root=str(root),
            base_ref="nonexistent-step10-baseline-tag-xyz",
            strict_signatures=False,
        )
        assert res["status"] == "UNVERIFIED", res
        assert res["status"] != "PASS"
        assert res["checked"] == 0


def test_evolution_verify_git_diff_returns_unverified_when_baseline_tag_missing():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "docs" / "baselines").mkdir(parents=True)
        (root / "security").mkdir(parents=True)
        (root / "docs" / "baselines" / "STEP1-5_BASELINE.json").write_text(
            json.dumps({"commit": "deadbeef", "files": {"core/app.py": {"sha256": "0" * 64}}}),
            encoding="utf-8",
        )
        (root / "security" / "protected_paths.yaml").write_text(
            yaml.safe_dump({"protected_directories": ["core/"], "allowed_step6_paths": []}),
            encoding="utf-8",
        )
        engine = PreservationEngine(repo_root=str(root))
        res = engine.verify_git_diff_integrity(base_ref="nonexistent-step5-tag-xyz")
        assert res["status"] == "UNVERIFIED", res
        assert res["status"] != "PASS"
        assert res["checked"] == 0
