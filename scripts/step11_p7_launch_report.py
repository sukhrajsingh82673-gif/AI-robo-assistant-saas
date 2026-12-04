#!/usr/bin/env python3
"""Step 11 Phase 7: evaluate the launch gate and write JSON + Markdown reports.

The gate is expected to report NOT_READY until the owner completes the external
gates (fix signatures, 7-day soak, pentest, pilot, render.yaml switch). This
script records that status honestly and exits 0.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.phase7.launch_report import build_launch_report

REPORTS_DIR = os.path.join(os.path.dirname(__file__), "..", "docs", "reports")


def main() -> int:
    report = build_launch_report()
    result = report["result"]
    json_path = os.path.abspath(os.path.join(REPORTS_DIR, "STEP11_P7_LAUNCH_GATE.json"))
    md_path = os.path.abspath(os.path.join(REPORTS_DIR, "STEP11_P7_LAUNCH_GATE.md"))
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    with open(md_path, "w", encoding="utf-8") as handle:
        handle.write(report["markdown"])
    print(f"launch gate status={result['status']} blockers={len(result['blockers'])}")
    for check in result["checks"]:
        print(f"  {check['status']:5s} {check['id']} {check['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
