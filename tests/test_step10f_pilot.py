import json
from pathlib import Path

from core.readiness.external_evidence import REQUIRED_EVIDENCE
from core.readiness.pilot_readiness import (
    CHARTER_PHRASES,
    evaluate_pilot_readiness,
    render_pilot_report,
)


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _build_repo(tmp_path):
    _write_json(tmp_path / "docs" / "baselines" / "STEP1-9_BASELINE.json", {"file_count": 1})
    bench = tmp_path / "docs" / "benchmarks" / "STEP8_BENCHMARK_REPORT.md"
    bench.parent.mkdir(parents=True, exist_ok=True)
    bench.write_text("Config C is non-inferior to the human baseline", encoding="utf-8")
    _write_json(tmp_path / "docs" / "reports" / "SAFETY_VIOLATIONS.json", {"critical_violations": 0})
    _write_json(
        tmp_path / "docs" / "pilot" / "SHADOW_MODE_EVIDENCE.json",
        {"status": "PASS", "external_writes_blocked": 1},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "KILL_SWITCH_DRILL.json",
        {"passed": True, "trip_latency_ms": 120},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "EXIT_DRILL.json",
        {"status": "PASS", "export_manifest_sha256": "a", "erasure_receipt_sha256": "b"},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "TAX_GATE_EVIDENCE.json",
        {"status": "PASS", "unverified_escalations": 0, "escalation_path": "human accountant"},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "RLS_EVIDENCE.json",
        {"status": "PASS", "cross_tenant_rows": 0},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "RESIDENCY_EVIDENCE.json",
        {"status": "PASS", "cross_region_writes": 0},
    )
    _write_json(
        tmp_path / "docs" / "pilot" / "GATEKEEPERS.json",
        {"signed": True, "executive_sponsor": "Exec", "dpo": "DPO"},
    )
    charter = tmp_path / "docs" / "pilot" / "PILOT_CHARTER_TEMPLATE.md"
    charter.write_text("\n".join(CHARTER_PHRASES), encoding="utf-8")
    rows = [
        f"| {eid} | Evidence | Owner | SUPPLIED | 2026-01-01 | 2030-01-01 | artifact |"
        for eid in REQUIRED_EVIDENCE
    ]
    index = tmp_path / "docs" / "reports" / "EXTERNAL_EVIDENCE_INDEX.md"
    index.write_text(
        "\n".join(
            [
                "| ID | Evidence | Owner role | Status | Supplied date | Expires | Reference |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                *rows,
            ]
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_all_artefacts_pass_and_never_go(tmp_path):
    repo = _build_repo(tmp_path)
    result = evaluate_pilot_readiness(repo)
    assert result["status"] == "READY_FOR_HUMAN_GO_DECISION", result["criteria_results"]
    assert result["passed_criteria"] == 12
    report = render_pilot_report(result)
    assert "READY_FOR_HUMAN_GO_DECISION" in report
    assert result["status"] != "GO"


def test_missing_evidence_fails_closed(tmp_path):
    repo = _build_repo(tmp_path)
    (repo / "docs" / "pilot" / "RLS_EVIDENCE.json").unlink()
    (repo / "docs" / "pilot" / "GATEKEEPERS.json").unlink()
    result = evaluate_pilot_readiness(repo)
    assert result["status"] == "NOT_READY"
    failed = {item["id"] for item in result["criteria_results"] if not item["passed"]}
    assert {"CRIT-09", "CRIT-12"}.issubset(failed)


def test_hardcoded_boolean_alone_cannot_pass(tmp_path):
    repo = _build_repo(tmp_path)
    _write_json(repo / "docs" / "pilot" / "GATEKEEPERS.json", {"signed": True})
    result = evaluate_pilot_readiness(repo)
    crit = next(item for item in result["criteria_results"] if item["id"] == "CRIT-12")
    assert crit["passed"] is False
    assert result["status"] == "NOT_READY"
