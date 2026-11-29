"""Step 10E operations readiness validation.

Runbooks are checked for required operational sections, and drills only count
when a real result record names an operator, timestamp, evidence artifact, and
PASS outcome. Missing or unexecuted drills fail closed.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
from typing import Any, Dict, List, Optional

REQUIRED_RUNBOOKS: Dict[str, List[str]] = {
    "docs/operations/database_restore.md": ["Preconditions", "Restore", "Verification", "Rollback", "Evidence"],
    "docs/operations/regional_failover.md": ["Preconditions", "Failover", "Verification", "Failback", "Evidence"],
    "docs/operations/queue_drain.md": ["Preconditions", "Drain", "Verification", "Resume", "Evidence"],
    "docs/operations/provider_outage.md": ["Detection", "Mitigation", "Customer communication", "Recovery", "Evidence"],
    "docs/operations/security_incident.md": ["Severity", "Containment", "Notification", "Forensics", "Evidence"],
    "docs/operations/key_compromise.md": ["Detection", "Revocation", "Rotation", "Customer impact", "Evidence"],
    "docs/operations/customer_incident_comms.md": ["Triggers", "Channels", "Templates", "Approval", "Evidence"],
    "docs/operations/rollback.md": ["Triggers", "Pre-checks", "Rollback", "Verification", "Evidence"],
    "docs/operations/oncall_escalation.md": ["Paging provider", "Severity matrix", "Escalation", "Handoff", "Evidence"],
    "docs/operations/backup_restore_drill.md": ["Scope", "Restore", "Verification", "Timing", "Evidence"],
}

REQUIRED_DRILLS: Dict[str, str] = {
    "DR-01": "PostgreSQL PITR restore",
    "DR-02": "Regional failover and failback",
    "DR-03": "Queue drain and resume",
    "DR-04": "Release rollback",
    "DR-05": "Key compromise and rotation",
    "DR-06": "Security incident tabletop",
}

ALLOWED_DRILL_STATUSES = {"PASS", "FAIL", "NOT_RUN"}


def _parse_timestamp(value: str) -> Optional[datetime.datetime]:
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _load_drills(path: pathlib.Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def validate_operations_readiness(repo_root: pathlib.Path) -> Dict[str, Any]:
    blockers: List[str] = []
    warnings: List[str] = []
    runbook_results: List[Dict[str, Any]] = []

    for relative, headings in REQUIRED_RUNBOOKS.items():
        path = repo_root / relative
        missing = [h for h in headings if not path.exists() or h.lower() not in path.read_text(encoding="utf-8").lower()]
        runbook_results.append(
            {
                "path": relative,
                "exists": path.exists(),
                "missing_sections": missing,
                "status": "PASS" if path.exists() and not missing else "FAIL",
            }
        )
        if not path.exists():
            blockers.append(f"Missing runbook: {relative}")
        elif missing:
            blockers.append(f"Runbook {relative} missing sections: {missing}")

    drill_path = repo_root / "docs" / "operations" / "DRILL_RESULTS.json"
    raw = _load_drills(drill_path)
    drill_results: List[Dict[str, Any]] = []
    if raw is None:
        blockers.append("Missing or invalid docs/operations/DRILL_RESULTS.json")
    else:
        entries = raw.get("drills", raw) if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            blockers.append("DRILL_RESULTS.json must contain a list or {'drills': [...]}")
            entries = []
        by_id = {str(item.get("id")): item for item in entries if isinstance(item, dict)}
        for drill_id, label in REQUIRED_DRILLS.items():
            item = by_id.get(drill_id)
            if item is None:
                blockers.append(f"{drill_id}: missing drill result ({label})")
                continue
            status = str(item.get("status", "")).upper()
            evidence = str(item.get("evidence", "")).strip()
            operator = str(item.get("operator", "")).strip()
            executed_at = _parse_timestamp(str(item.get("executed_at", "")))
            item_blockers: List[str] = []
            if status not in ALLOWED_DRILL_STATUSES:
                item_blockers.append(f"invalid status {status or '<empty>'}")
            elif status != "PASS":
                item_blockers.append(f"status is {status}")
            if not operator or operator in {"-", "TBD", "UNASSIGNED"}:
                item_blockers.append("no operator")
            if executed_at is None:
                item_blockers.append("no valid executed_at")
            if not evidence or evidence in {"-", "TBD"}:
                item_blockers.append("no evidence artifact")
            elif not (repo_root / evidence).exists() and not pathlib.Path(evidence).is_absolute():
                item_blockers.append(f"evidence artifact not found: {evidence}")
            drill_results.append(
                {
                    "id": drill_id,
                    "label": label,
                    "status": status,
                    "operator": operator,
                    "executed_at": item.get("executed_at"),
                    "evidence": evidence,
                    "blockers": item_blockers,
                }
            )
            blockers.extend(f"{drill_id}: {reason}" for reason in item_blockers)

    oncall = repo_root / "docs" / "operations" / "ONCALL_ROTA.md"
    if not oncall.exists():
        blockers.append("Missing docs/operations/ONCALL_ROTA.md")
    else:
        text = oncall.read_text(encoding="utf-8").lower()
        for phrase in ("paging provider", "primary", "secondary", "escalation"):
            if phrase not in text:
                blockers.append(f"ONCALL_ROTA.md missing '{phrase}'")

    return {
        "status": "PASS" if not blockers else "FAIL",
        "evaluated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "runbooks": runbook_results,
        "drills": drill_results,
        "blockers": blockers,
        "warnings": warnings,
    }


def render_operations_report(result: Dict[str, Any]) -> str:
    lines = [
        "# Step 10E Operations Readiness Report",
        "",
        f"> Evaluated: `{result['evaluated_at']}`  ",
        f"> Status: **{result['status']}**",
        "",
        "## Runbooks",
        "",
        "| Runbook | Exists | Missing sections | Status |",
        "| :--- | :---: | :--- | :---: |",
    ]
    for item in result["runbooks"]:
        lines.append(
            f"| `{item['path']}` | {'yes' if item['exists'] else 'no'} | "
            f"{', '.join(item['missing_sections']) or '-'} | {item['status']} |"
        )
    lines.extend(
        [
            "",
            "## Drills",
            "",
            "| ID | Drill | Status | Operator | Executed | Evidence |",
            "| :--- | :--- | :---: | :--- | :--- | :--- |",
        ]
    )
    for item in result["drills"]:
        lines.append(
            f"| `{item['id']}` | {item['label']} | {item['status']} | "
            f"{item['operator'] or '-'} | {item['executed_at'] or '-'} | `{item['evidence'] or '-'}` |"
        )
    lines.extend(["", "## Blockers", ""])
    if result["blockers"]:
        lines.extend(f"- {blocker}" for blocker in result["blockers"])
    else:
        lines.append("- None.")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Step 10E operations readiness")
    parser.add_argument("--report", default="docs/operations/OPERATIONS_READINESS_REPORT.md")
    args = parser.parse_args(argv)
    repo_root = pathlib.Path(__file__).resolve().parent.parent.parent
    result = validate_operations_readiness(repo_root)
    report_path = repo_root / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_operations_report(result), encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
