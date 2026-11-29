import json
from pathlib import Path

from core.readiness import launch_gate


def test_missing_artifacts_are_not_ready_and_never_go(tmp_path):
    (tmp_path / "docs" / "reports").mkdir(parents=True)
    (tmp_path / "docs" / "operations").mkdir(parents=True)
    result = launch_gate.evaluate_launch_gate(tmp_path)
    assert result["status"] == "NOT_READY"
    assert result["go_emitted"] is False
    assert result["owner_decision_required"] is True
    assert result["blockers"]
    report = launch_gate.render_launch_report(result)
    assert "NOT_READY" in report
    assert "never emits" in report


def test_all_checks_pass_only_yields_owner_decision(tmp_path, monkeypatch):
    (tmp_path / "docs" / "baselines").mkdir(parents=True)
    (tmp_path / "docs" / "reports").mkdir(parents=True)
    (tmp_path / "docs" / "operations").mkdir(parents=True)
    (tmp_path / "docs" / "baselines" / "STEP1-9_BASELINE.json").write_text(
        json.dumps({"file_count": 1}), encoding="utf-8"
    )
    (tmp_path / "docs" / "operations" / "step10c-soak.json").write_text(
        json.dumps({"status": "PASS", "observed_duration_seconds": 7 * 24 * 3600}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_integration_compose",
        lambda root: {"status": "PASS", "services": ["api"], "errors": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_external_evidence",
        lambda path: {"status": "PASS", "supplied_count": 12, "required_count": 12, "blockers": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_operations_readiness",
        lambda root: {"status": "PASS", "drills": [1], "blockers": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "evaluate_pilot_readiness",
        lambda root: {
            "status": "READY_FOR_HUMAN_GO_DECISION",
            "passed_criteria": 12,
            "total_criteria": 12,
            "criteria_results": [],
        },
    )
    monkeypatch.setattr(
        launch_gate,
        "_fix_lane_status",
        lambda root: {"status": "PASS", "requests": [1], "blockers": []},
    )
    result = launch_gate.evaluate_launch_gate(tmp_path)
    assert result["status"] == "READY_FOR_OWNER_GO_DECISION"
    assert result["status"] != "GO"
    assert result["go_emitted"] is False


def test_short_soak_blocks_launch(tmp_path, monkeypatch):
    (tmp_path / "docs" / "baselines").mkdir(parents=True)
    (tmp_path / "docs" / "reports").mkdir(parents=True)
    (tmp_path / "docs" / "operations").mkdir(parents=True)
    (tmp_path / "docs" / "baselines" / "STEP1-9_BASELINE.json").write_text(
        json.dumps({"file_count": 1}), encoding="utf-8"
    )
    (tmp_path / "docs" / "operations" / "step10c-soak.json").write_text(
        json.dumps({"status": "PASS", "observed_duration_seconds": 60}), encoding="utf-8"
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_integration_compose",
        lambda root: {"status": "PASS", "services": [], "errors": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_external_evidence",
        lambda path: {"status": "PASS", "supplied_count": 12, "required_count": 12, "blockers": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "validate_operations_readiness",
        lambda root: {"status": "PASS", "drills": [], "blockers": []},
    )
    monkeypatch.setattr(
        launch_gate,
        "evaluate_pilot_readiness",
        lambda root: {
            "status": "READY_FOR_HUMAN_GO_DECISION",
            "passed_criteria": 12,
            "total_criteria": 12,
            "criteria_results": [],
        },
    )
    monkeypatch.setattr(
        launch_gate,
        "_fix_lane_status",
        lambda root: {"status": "PASS", "requests": [], "blockers": []},
    )
    result = launch_gate.evaluate_launch_gate(tmp_path)
    assert result["status"] == "NOT_READY"
    assert any("7 days" in blocker for blocker in result["blockers"])
