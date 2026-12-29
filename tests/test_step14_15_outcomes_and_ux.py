"""Steps 14 & 15 tests: KPI recomputation, human baseline, owner brief, 5 UI states & EN/HI/PA i18n."""

from __future__ import annotations

from core.outcomes_brief import (
    EXECUTION_UI_STATES,
    OWNER_UX_I18N,
    RawMissionOutcome,
    display_execution_state,
    generate_owner_brief,
    recompute_outcomes_and_baseline,
)


def test_outcomes_recomputed_human_baseline_and_ux_states() -> None:
    assert EXECUTION_UI_STATES == ("proposed", "approved", "executing", "completed", "VERIFIED")
    for lang in ("en", "hi", "pa"):
        assert set(OWNER_UX_I18N[lang].keys()) == {"approve", "reject", "emergency_stop", "verified"}

    r1 = RawMissionOutcome("m1", "sales", 10000, 1000, 60.0, 12.0, 3000, False, True, True)
    r2 = RawMissionOutcome("m2", "marketing", 5000, 2000, 40.0, 20.0, 2000, True, False, True)

    # Agent claiming success WITHOUT independent verification is NEVER shown as VERIFIED
    assert display_execution_state(r1) == "VERIFIED"
    assert display_execution_state(r2) == "completed"

    metrics = recompute_outcomes_and_baseline([r1, r2])
    assert metrics["verified_revenue_minor"] == 10000.0
    assert metrics["total_cost_minor"] == 3000.0
    assert metrics["error_rate"] == 0.5
    assert metrics["time_saved_pct"] == 68.0
    assert metrics["cost_delta_minor"] == -2000.0

    brief = generate_owner_brief([r1, r2], period="weekly")
    assert brief["best_department"] == "sales"
    assert brief["failed_missions"] == ["m2"]
