"""Step 10G launch readiness gate.

The gate consumes generated artefacts and external evidence. It never emits
``GO``. Its strongest result is ``READY_FOR_OWNER_GO_DECISION``.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
from typing import Any, Dict, List, Optional

from core.readiness.external_evidence import validate_external_evidence
from core.readiness.integration_env import validate_integration_compose
from core.readiness.operations_readiness import validate_operations_readiness
from core.readiness.pilot_readiness import evaluate_pilot_readiness

SEVEN_DAYS_SECONDS = 7 * 24 * 60 * 60


def _read_json(path: pathlib.Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _fix_lane_status(repo_root: pathlib.Path) -> Dict[str, Any]:
    requests = sorted((repo_root / "security" / "fix_requests").glob("fix-*.md"))
    blockers: List[str] = []
    rows: List[Dict[str, Any]] = []
    for path in requests:
        text = path.read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if not match:
            blockers.append(f"{path.name}: missing YAML frontmatter")
            continue
        try:
            import yaml

            data = yaml.safe_load(match.group(1)) or {}
        except Exception as exc:
            blockers.append(f"{path.name}: invalid frontmatter ({type(exc).__name__})")
            continue
        review = (data.get("opencode_review") or {}).get("status", "PENDING")
        signature = (data.get("owner_signature") or {})
        signed = signature.get("signed") is True
        rows.append(
            {
                "fix_id": data.get("fix_id", path.stem),
                "review": review,
                "signed": signed,
            }
        )
        if str(review).upper() not in {"APPROVED", "PASS", "PASSED"}:
            blockers.append(f"{path.stem}: OpenCode review is {review}")
        if not signed:
            blockers.append(f"{path.stem}: owner signature missing")
    if not requests:
        blockers.append("No Rule 85 fix requests found")
    return {"status": "PASS" if not blockers else "FAIL", "requests": rows, "blockers": blockers}


def evaluate_launch_gate(repo_root: pathlib.Path) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    baseline = repo_root / "docs" / "baselines" / "STEP1-9_BASELINE.json"
    baseline_data = _read_json(baseline)
    checks.append(
        {
            "id": "10A",
            "name": "Cumulative Step 1-9 baseline",
            "status": "PASS" if baseline_data and baseline_data.get("file_count") else "FAIL",
            "detail": str(baseline.relative_to(repo_root)),
            "blockers": [] if baseline_data else ["baseline missing or empty"],
        }
    )

    compose = validate_integration_compose(repo_root)
    checks.append(
        {
            "id": "10B",
            "name": "Integration environment as code",
            "status": compose["status"],
            "detail": f"{len(compose.get('services', []))} services",
            "blockers": list(compose.get("errors") or []),
        }
    )

    soak = _read_json(repo_root / "docs" / "operations" / "step10c-soak.json")
    soak_seconds = float((soak or {}).get("observed_duration_seconds", 0))
    soak_blockers = []
    if soak is None:
        soak_blockers.append("missing docs/operations/step10c-soak.json")
    elif soak.get("status") != "PASS":
        soak_blockers.append(f"soak status is {soak.get('status')}")
    if soak_seconds < SEVEN_DAYS_SECONDS:
        soak_blockers.append(
            f"soak duration {soak_seconds:.0f}s is below the required 7 days"
        )
    checks.append(
        {
            "id": "10C",
            "name": "Lifecycle and 7-day soak",
            "status": "PASS" if not soak_blockers else "FAIL",
            "detail": f"{soak_seconds:.0f}s observed",
            "blockers": soak_blockers,
        }
    )

    evidence = validate_external_evidence(repo_root / "docs" / "reports" / "EXTERNAL_EVIDENCE_INDEX.md")
    checks.append(
        {
            "id": "10D",
            "name": "External evidence index",
            "status": evidence["status"],
            "detail": f"{evidence['supplied_count']}/{evidence['required_count']} supplied",
            "blockers": evidence["blockers"],
        }
    )

    operations = validate_operations_readiness(repo_root)
    checks.append(
        {
            "id": "10E",
            "name": "Operations runbooks and drills",
            "status": operations["status"],
            "detail": f"{len(operations['drills'])} drills",
            "blockers": operations["blockers"],
        }
    )

    pilot = evaluate_pilot_readiness(repo_root)
    checks.append(
        {
            "id": "10F",
            "name": "Pilot readiness",
            "status": "PASS" if pilot["status"] == "READY_FOR_HUMAN_GO_DECISION" else "FAIL",
            "detail": f"{pilot['passed_criteria']}/{pilot['total_criteria']} criteria",
            "blockers": [
                blocker
                for item in pilot["criteria_results"]
                for blocker in item["blockers"]
            ],
        }
    )

    fix_lane = _fix_lane_status(repo_root)
    checks.append(
        {
            "id": "10B-FIX",
            "name": "Rule 85 fix lane",
            "status": fix_lane["status"],
            "detail": f"{len(fix_lane['requests'])} requests",
            "blockers": fix_lane["blockers"],
        }
    )

    blockers = [f"{check['id']}: {b}" for check in checks for b in check["blockers"]]
    ready = all(check["status"] == "PASS" for check in checks)
    status = "READY_FOR_OWNER_GO_DECISION" if ready else "NOT_READY"
    return {
        "status": status,
        "evaluated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "checks": checks,
        "blockers": blockers,
        "owner_decision_required": True,
        "go_emitted": False,
    }


def render_launch_report(result: Dict[str, Any]) -> str:
    lines = [
        "# Step 10 Launch Readiness Report",
        "",
        f"> Evaluated: `{result['evaluated_at']}`  ",
        f"> Status: **{result['status']}**  ",
        "> The gate never emits `GO`. A human owner must decide and sign.",
        "",
        "| Gate | Check | Status | Detail |",
        "| :--- | :--- | :---: | :--- |",
    ]
    for check in result["checks"]:
        lines.append(
            f"| `{check['id']}` | {check['name']} | {check['status']} | {check['detail']} |"
        )
    lines.extend(["", "## Blockers", ""])
    if result["blockers"]:
        lines.extend(f"- {blocker}" for blocker in result["blockers"])
    else:
        lines.append("- None. Owner go/no-go decision is still required.")
    lines.extend(
        [
            "",
            "## Owner Decision",
            "",
            "```text",
            "EXECUTIVE SPONSOR: __________________________   DATE: ______________",
            "DPO / LEGAL:       __________________________   DATE: ______________",
            "DECISION:          [ ] GO   [ ] NO-GO",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Step 10G launch readiness gate")
    parser.add_argument("--report", default="docs/reports/LAUNCH_READINESS_REPORT.md")
    args = parser.parse_args(argv)
    repo_root = pathlib.Path(__file__).resolve().parent.parent.parent
    result = evaluate_launch_gate(repo_root)
    report_path = repo_root / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_launch_report(result), encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "READY_FOR_OWNER_GO_DECISION" else 1


if __name__ == "__main__":
    raise SystemExit(main())
