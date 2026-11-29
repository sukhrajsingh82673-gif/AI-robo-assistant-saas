#!/usr/bin/env python3
"""Rule 85 Fix-Lane CI Gate & Tracker Updater."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.readiness.fix_lane import (
    build_fix_tracker,
    render_fix_tracker_markdown,
    validate_fix_lane,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Step 10 Rule 85 fix requests.")
    parser.add_argument(
        "--write-tracker",
        action="store_true",
        help="Regenerate security/fix_requests/TRACKER.md from fix-*.md records.",
    )
    args = parser.parse_args()

    if args.write_tracker:
        tracker_path = REPO_ROOT / "security" / "fix_requests" / "TRACKER.md"
        tracker_path.write_text(render_fix_tracker_markdown(REPO_ROOT), encoding="utf-8")

    # Enforce Rule 85 & Rule 87 strictly by default in CLI/CI.
    res = validate_fix_lane(REPO_ROOT, strict_signatures=True)
    summary = build_fix_tracker(REPO_ROOT)
    print(
        json.dumps(
            {"gate": res, "tracker": summary},
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
