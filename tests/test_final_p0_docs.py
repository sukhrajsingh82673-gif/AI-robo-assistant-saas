"""Final Phase 0 artifacts: baseline report, handoff, cold-start CI."""

from __future__ import annotations

import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_final_baseline_report_exists_with_statuses():
    text = (REPO_ROOT / "docs" / "reports" / "FINAL_BASELINE.md").read_text(encoding="utf-8")
    for status in (
        "LIVE_VERIFIED",
        "PARTIAL",
        "SANDBOX",
        "NOT_CONFIGURED",
        "NOT_IMPLEMENTED",
        "UNVERIFIED_ON_REAL_HOST",
        "BROKEN",
    ):
        assert status in text
    assert "checked_on" in text
    assert "source" in text.lower()


def test_cold_start_workflow_and_smoke_script_exist():
    workflow = (REPO_ROOT / ".github" / "workflows" / "ci-final.yml").read_text(encoding="utf-8")
    assert "cold-start" in workflow
    assert "scripts/cold_start_smoke.py" in workflow
    assert "/readyz" in workflow
    assert (REPO_ROOT / "scripts" / "cold_start_smoke.py").exists()


def test_phase_zero_handoff_exists():
    text = (REPO_ROOT / "docs" / "reviews" / "final-p0-handoff.md").read_text(encoding="utf-8")
    assert "A1" in text and "A5" in text
    assert "fix-030" in text
