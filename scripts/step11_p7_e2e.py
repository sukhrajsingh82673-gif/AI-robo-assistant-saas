#!/usr/bin/env python3
"""Step 11 Phase 7: run the end-to-end company proof and write a JSON report."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.phase7.e2e import run_e2e

REPORT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "docs", "reports", "STEP11_P7_E2E.json"
)


def main() -> int:
    report = run_e2e()
    with open(os.path.abspath(REPORT_PATH), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(f"e2e status={report['status']} launch_gate={report['launch_gate_status']}")
    for name, passed in report["checks"].items():
        print(f"  {'PASS' if passed else 'FAIL'} {name}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
