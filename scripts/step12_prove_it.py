#!/usr/bin/env python3
"""Step 12 Phase 7 — prove-it gate.

Runs the launch-readiness gates in one place and writes ``STEP12_PROVE_IT.json``
plus a Markdown summary. It reports flaky or failing gates honestly; it never
emits a GO.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GATE_TESTS = [
    "tests/test_step12_p0_reports.py",
    "tests/test_step12_p1_health.py",
    "tests/test_step12_p2_models.py",
    "tests/test_step12_p3_cockpit.py",
    "tests/test_step12_p4_scheduler_connectors.py",
    "tests/test_step12_p5_pilot.py",
    "tests/test_step12_p6_docs_gate.py",
    "tests/test_step11_p0_phase0.py",
    "tests/test_preservation_step10.py",
    "tests/test_step10a_gap_register.py",
    "tests/test_step10b_fix_lane.py",
    "tests/test_step10g_launch_gate.py",
]

COMMANDS = [
    ("report_freshness", [sys.executable, "scripts/check_generated_reports_fresh.py"]),
    ("deploy_drift", [sys.executable, "scripts/check_deploy_drift.py", "--release-branch", "main"]),
    ("gate_tests", [sys.executable, "-m", "pytest", "-q", *GATE_TESTS]),
]


def _run(name, command):
    proc = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True)
    output = (proc.stdout or "") + (proc.stderr or "")
    return {
        "name": name,
        "command": " ".join(command[1:]),
        "exit_code": proc.returncode,
        "passed": proc.returncode == 0,
        "output_tail": output[-2000:],
    }


def _gate_verdict():
    path = ROOT / "docs" / "reports" / "STEP11_P7_LAUNCH_GATE.json"
    try:
        gate = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"verdict": "UNKNOWN", "go_emitted": False}
    return {
        "verdict": gate.get("status"),
        "go_emitted": bool(gate.get("go_emitted")),
    }


def main() -> int:
    checks = [_run(name, command) for name, command in COMMANDS]
    gate = _gate_verdict()
    status = "PASS" if all(check["passed"] for check in checks) else "FAIL"
    result = {
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "launch_verdict": gate["verdict"],
        "go_emitted": gate["go_emitted"],
        "checks": checks,
    }

    artifacts = ROOT / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "step12_prove_it.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    lines = [
        "# Step 12 — Prove It",
        "",
        f"- **Builder gates:** {status}",
        f"- **Launch gate verdict:** {gate['verdict']}",
        f"- **GO emitted:** {gate['go_emitted']}",
        "",
        "| Gate | Result |",
        "|---|---|",
    ]
    for check in checks:
        lines.append(f"| {check['name']} | {'PASS' if check['passed'] else 'FAIL'} |")
    lines += [
        "",
        "A `NOT_READY` verdict is expected until the owner clears signing, licence,",
        "deploy approval, credentials, soak, DR, and audit blockers.",
        "",
    ]
    (artifacts / "step12_prove_it.md").write_text("\n".join(lines), encoding="utf-8")

    print(json.dumps({
        "status": status,
        "launch_verdict": gate["verdict"],
        "go_emitted": gate["go_emitted"],
        "checks": {check["name"]: check["passed"] for check in checks},
    }, sort_keys=True))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
