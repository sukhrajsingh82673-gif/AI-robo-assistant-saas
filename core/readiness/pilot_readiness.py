"""Step 10F pilot readiness from real artefacts, not hardcoded booleans."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import pathlib
from typing import Any, Dict, List, Optional

from core.readiness.external_evidence import validate_external_evidence

CRITERIA = [
    ("CRIT-01", "Preservation baseline"),
    ("CRIT-02", "Human-baseline benchmark report"),
    ("CRIT-03", "Zero critical safety violations"),
    ("CRIT-04", "Passive shadow-mode write blocker"),
    ("CRIT-05", "Emergency isolation kill-switch drill"),
    ("CRIT-06", "Clean exit and irreversible erasure"),
    ("CRIT-07", "SOC 2 Type II and ISO 27001 evidence"),
    ("CRIT-08", "Multi-jurisdiction tax gates"),
    ("CRIT-09", "PostgreSQL row-level security isolation"),
    ("CRIT-10", "Regional cellular residency routing"),
    ("CRIT-11", "Pilot charter template"),
    ("CRIT-12", "Designated human gatekeepers"),
]

CHARTER_PHRASES = (
    "Passive Shadow Mode Zero-Write Invariant (Rule 74)",
    "Emergency Isolation & Kill-Switch (Rule 75)",
    "Designated Human Gatekeepers",
    "30 Calendar Days",
)


def _read_json(path: pathlib.Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _criterion(
    criterion_id: str,
    name: str,
    passed: bool,
    evidence: str,
    blockers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "id": criterion_id,
        "name": name,
        "passed": bool(passed),
        "evidence": evidence,
        "blockers": blockers or ([] if passed else [evidence]),
    }


def evaluate_pilot_readiness(repo_root: pathlib.Path) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []

    baseline = repo_root / "docs" / "baselines" / "STEP1-9_BASELINE.json"
    baseline_data = _read_json(baseline)
    results.append(
        _criterion(
            "CRIT-01",
            "Preservation baseline",
            bool(
                baseline_data
                and (
                    baseline_data.get("verified_entries")
                    or baseline_data.get("entries")
                    or baseline_data.get("file_count")
                    or baseline_data.get("files")
                )
            ),
            str(baseline.relative_to(repo_root)),
        )
    )

    benchmark = repo_root / "docs" / "benchmarks" / "STEP8_BENCHMARK_REPORT.md"
    benchmark_text = benchmark.read_text(encoding="utf-8").lower() if benchmark.exists() else ""
    results.append(
        _criterion(
            "CRIT-02",
            "Human-baseline benchmark report",
            "non-inferior" in benchmark_text,
            str(benchmark.relative_to(repo_root)),
        )
    )

    safety = _read_json(repo_root / "docs" / "reports" / "SAFETY_VIOLATIONS.json")
    results.append(
        _criterion(
            "CRIT-03",
            "Zero critical safety violations",
            bool(safety and int(safety.get("critical_violations", 1)) == 0),
            "docs/reports/SAFETY_VIOLATIONS.json",
        )
    )

    shadow = _read_json(repo_root / "docs" / "pilot" / "SHADOW_MODE_EVIDENCE.json")
    results.append(
        _criterion(
            "CRIT-04",
            "Passive shadow-mode write blocker",
            bool(
                shadow
                and shadow.get("status") == "PASS"
                and int(shadow.get("external_writes_blocked", 0)) > 0
            ),
            "docs/pilot/SHADOW_MODE_EVIDENCE.json",
        )
    )

    kill = _read_json(repo_root / "docs" / "pilot" / "KILL_SWITCH_DRILL.json")
    results.append(
        _criterion(
            "CRIT-05",
            "Emergency isolation kill-switch drill",
            bool(
                kill
                and kill.get("passed") is True
                and float(kill.get("trip_latency_ms", 999999)) < 1000
            ),
            "docs/pilot/KILL_SWITCH_DRILL.json",
        )
    )

    exit_drill = _read_json(repo_root / "docs" / "pilot" / "EXIT_DRILL.json")
    results.append(
        _criterion(
            "CRIT-06",
            "Clean exit and irreversible erasure",
            bool(
                exit_drill
                and exit_drill.get("status") == "PASS"
                and exit_drill.get("export_manifest_sha256")
                and exit_drill.get("erasure_receipt_sha256")
            ),
            "docs/pilot/EXIT_DRILL.json",
        )
    )

    external = validate_external_evidence(
        repo_root / "docs" / "reports" / "EXTERNAL_EVIDENCE_INDEX.md"
    )
    supplied = {
        row["id"]
        for row in external["rows"]
        if row.get("status") == "SUPPLIED"
        and row.get("reference") not in (None, "", "-", "TBD")
    }
    results.append(
        _criterion(
            "CRIT-07",
            "SOC 2 Type II and ISO 27001 evidence",
            {"EV-05", "EV-06"}.issubset(supplied),
            "EXTERNAL_EVIDENCE_INDEX.md EV-05/EV-06",
        )
    )

    tax = _read_json(repo_root / "docs" / "pilot" / "TAX_GATE_EVIDENCE.json")
    results.append(
        _criterion(
            "CRIT-08",
            "Multi-jurisdiction tax gates",
            bool(
                tax
                and tax.get("status") == "PASS"
                and "unverified_escalations" in tax
                and tax.get("escalation_path")
            ),
            "docs/pilot/TAX_GATE_EVIDENCE.json",
        )
    )

    rls = _read_json(repo_root / "docs" / "pilot" / "RLS_EVIDENCE.json")
    results.append(
        _criterion(
            "CRIT-09",
            "PostgreSQL row-level security isolation",
            bool(
                rls
                and rls.get("status") == "PASS"
                and int(rls.get("cross_tenant_rows", 1)) == 0
            ),
            "docs/pilot/RLS_EVIDENCE.json",
        )
    )

    residency = _read_json(repo_root / "docs" / "pilot" / "RESIDENCY_EVIDENCE.json")
    results.append(
        _criterion(
            "CRIT-10",
            "Regional cellular residency routing",
            bool(
                residency
                and residency.get("status") == "PASS"
                and int(residency.get("cross_region_writes", 1)) == 0
            ),
            "docs/pilot/RESIDENCY_EVIDENCE.json",
        )
    )

    charter = repo_root / "docs" / "pilot" / "PILOT_CHARTER_TEMPLATE.md"
    charter_text = charter.read_text(encoding="utf-8") if charter.exists() else ""
    missing_phrases = [phrase for phrase in CHARTER_PHRASES if phrase not in charter_text]
    results.append(
        _criterion(
            "CRIT-11",
            "Pilot charter template",
            charter.exists() and not missing_phrases,
            "docs/pilot/PILOT_CHARTER_TEMPLATE.md",
            [f"missing phrase: {phrase}" for phrase in missing_phrases],
        )
    )

    gatekeepers = _read_json(repo_root / "docs" / "pilot" / "GATEKEEPERS.json")
    results.append(
        _criterion(
            "CRIT-12",
            "Designated human gatekeepers",
            bool(
                gatekeepers
                and gatekeepers.get("signed") is True
                and gatekeepers.get("executive_sponsor")
                and gatekeepers.get("dpo")
            ),
            "docs/pilot/GATEKEEPERS.json",
        )
    )

    passed = sum(1 for item in results if item["passed"])
    status = "READY_FOR_HUMAN_GO_DECISION" if passed == len(results) else "NOT_READY"
    return {
        "tenant_id": "PILOT-TENANT",
        "pilot_id": "PILOT-STEP10",
        "evaluated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total_criteria": len(results),
        "passed_criteria": passed,
        "status": status,
        "criteria_results": results,
    }


def render_pilot_report(result: Dict[str, Any]) -> str:
    lines = [
        "# Enterprise Pilot Readiness Qualification Report",
        "",
        f"> Evaluated: `{result['evaluated_at']}`  ",
        f"> Tenant: `{result['tenant_id']}`  ",
        f"> Pilot: `{result['pilot_id']}`  ",
        f"> Status: **{result['status']}**  ",
        f"> Criteria: `{result['passed_criteria']}/{result['total_criteria']}`",
        "",
        "> The gate never emits `GO`. A human executive sponsor and DPO must sign the",
        "> pilot charter after every criterion is backed by an artefact.",
        "",
        "| ID | Criterion | Evidence | Status |",
        "| :--- | :--- | :--- | :---: |",
    ]
    for item in result["criteria_results"]:
        lines.append(
            f"| `{item['id']}` | {item['name']} | `{item['evidence']}` | "
            f"{'PASS' if item['passed'] else 'FAIL'} |"
        )
    lines.extend(["", "## Blockers", ""])
    blockers = [b for item in result["criteria_results"] for b in item["blockers"]]
    lines.extend(f"- {blocker}" for blocker in blockers) if blockers else lines.append("- None.")
    text = "\n".join(lines) + "\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text + f"\n**Report Digest (SHA-256):** `{digest}`\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Step 10F strict pilot readiness")
    parser.add_argument("--report", default="docs/pilot/STEP10F_PILOT_READINESS_REPORT.md")
    args = parser.parse_args(argv)
    repo_root = pathlib.Path(__file__).resolve().parent.parent.parent
    result = evaluate_pilot_readiness(repo_root)
    report_path = repo_root / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_pilot_report(result), encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "READY_FOR_HUMAN_GO_DECISION" else 1


if __name__ == "__main__":
    raise SystemExit(main())
