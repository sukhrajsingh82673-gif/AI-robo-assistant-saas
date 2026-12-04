"""Step 12 Phase 0 acceptance: generated launch-gate report is titled for Step 12."""

from core.readiness.launch_gate import render_launch_report


def _minimal_result():
    return {
        "evaluated_at": "2026-12-04T00:00:00+00:00",
        "status": "NOT_READY",
        "checks": [],
        "blockers": ["example blocker"],
    }


def test_launch_report_is_titled_for_step_12():
    markdown = render_launch_report(_minimal_result())
    assert markdown.splitlines()[0] == "# Step 12 Launch Readiness Report"
