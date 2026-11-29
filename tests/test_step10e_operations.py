import json
from pathlib import Path

from core.readiness.operations_readiness import (
    REQUIRED_DRILLS,
    REQUIRED_RUNBOOKS,
    render_operations_report,
    validate_operations_readiness,
)


def _build_repo(tmp_path):
    for relative, headings in REQUIRED_RUNBOOKS.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(f"## {h}\ncontent" for h in headings), encoding="utf-8")
    oncall = tmp_path / "docs" / "operations" / "ONCALL_ROTA.md"
    oncall.write_text(
        "paging provider\nprimary\nsecondary\nescalation\n", encoding="utf-8"
    )
    evidence = tmp_path / "docs" / "operations" / "evidence" / "drill.txt"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text("drill evidence", encoding="utf-8")
    drills = []
    for drill_id in REQUIRED_DRILLS:
        drills.append(
            {
                "id": drill_id,
                "status": "PASS",
                "operator": "sre@example",
                "executed_at": "2026-06-01T12:00:00Z",
                "evidence": "docs/operations/evidence/drill.txt",
            }
        )
    (tmp_path / "docs" / "operations" / "DRILL_RESULTS.json").write_text(
        json.dumps({"drills": drills}), encoding="utf-8"
    )
    return tmp_path


def test_complete_operations_artifacts_pass(tmp_path):
    repo = _build_repo(tmp_path)
    result = validate_operations_readiness(repo)
    assert result["status"] == "PASS", result["blockers"]
    report = render_operations_report(result)
    assert "# Step 10E Operations Readiness Report" in report
    assert "DR-01" in report


def test_missing_runbook_and_unrun_drill_fail(tmp_path):
    repo = _build_repo(tmp_path)
    (repo / "docs" / "operations" / "queue_drain.md").unlink()
    data = json.loads((repo / "docs" / "operations" / "DRILL_RESULTS.json").read_text())
    data["drills"][0]["status"] = "NOT_RUN"
    data["drills"][0]["operator"] = "UNASSIGNED"
    data["drills"][0]["evidence"] = "-"
    (repo / "docs" / "operations" / "DRILL_RESULTS.json").write_text(json.dumps(data))
    result = validate_operations_readiness(repo)
    assert result["status"] == "FAIL"
    joined = " ".join(result["blockers"])
    assert "queue_drain.md" in joined
    assert "DR-01" in joined and "NOT_RUN" in joined


def test_missing_evidence_and_bad_timestamp_fail(tmp_path):
    repo = _build_repo(tmp_path)
    data = json.loads((repo / "docs" / "operations" / "DRILL_RESULTS.json").read_text())
    data["drills"][1]["evidence"] = "docs/operations/evidence/missing.txt"
    data["drills"][1]["executed_at"] = "not-a-date"
    (repo / "docs" / "operations" / "DRILL_RESULTS.json").write_text(json.dumps(data))
    result = validate_operations_readiness(repo)
    assert result["status"] == "FAIL"
    joined = " ".join(result["blockers"])
    assert "DR-02" in joined and "evidence artifact not found" in joined
    assert "DR-02" in joined and "executed_at" in joined
