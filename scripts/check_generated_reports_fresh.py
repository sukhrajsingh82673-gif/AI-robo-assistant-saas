#!/usr/bin/env python3
"""Step 12 Phase 0: fail when generated truth reports drift from the code/data.

The fix tracker and gap register are deterministic, so they must match byte for
byte. The capability truth table embeds timings and provider refs, so we compare
the meaningful content instead: each capability's status.

Exit code 0 = fresh, 1 = stale (print what drifted).
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.readiness.fix_lane import render_fix_tracker_markdown
from core.readiness.gap_register import generate_gap_register_markdown

_STATUS_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*\*\*([^*]+)\*\*")


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def _capability_status(text: str) -> dict[str, str]:
    statuses: dict[str, str] = {}
    for line in text.splitlines():
        match = _STATUS_ROW.match(line)
        if match:
            statuses[match.group(1)] = match.group(2).strip()
    return statuses


def _generate_capability_report(destination: pathlib.Path) -> None:
    clean_db = pathlib.Path(tempfile.mkdtemp(prefix="step12-cap-db-")) / "capability.db"
    env = {
        **os.environ,
        "ZONATA_DB_PATH": str(clean_db),
        "ZONATA_DB_DIALECT": "sqlite",
        "ZONATA_TEST_MODE": "1",
    }
    subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reality_probe.py"), "--out", str(destination)],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
        capture_output=True,
    )


def main() -> int:
    errors: list[str] = []

    expected_tracker = render_fix_tracker_markdown(REPO_ROOT)
    tracker_path = REPO_ROOT / "security" / "fix_requests" / "TRACKER.md"
    if not tracker_path.exists() or _read(tracker_path) != expected_tracker:
        errors.append("security/fix_requests/TRACKER.md is stale (run scripts/check_fix_lane.py --write-tracker)")

    expected_gap = generate_gap_register_markdown(repo_root=str(REPO_ROOT))
    gap_path = REPO_ROOT / "docs" / "reports" / "GAP_REGISTER.md"
    if not gap_path.exists() or _read(gap_path) != expected_gap:
        errors.append("docs/reports/GAP_REGISTER.md is stale (regenerate from core.readiness.gap_register)")

    cap_path = REPO_ROOT / "docs" / "reports" / "CAPABILITY_STATUS.md"
    generated_cap = pathlib.Path(tempfile.mkdtemp(prefix="step12-cap-")) / "CAPABILITY_STATUS.md"
    _generate_capability_report(generated_cap)
    if not cap_path.exists() or _capability_status(_read(cap_path)) != _capability_status(_read(generated_cap)):
        errors.append("docs/reports/CAPABILITY_STATUS.md statuses are stale vs scripts/reality_probe.py")

    if errors:
        print("Generated report freshness: FAIL")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("Generated report freshness: PASS (tracker, gap register, capability table)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
