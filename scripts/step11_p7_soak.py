#!/usr/bin/env python3
"""Step 11 Phase 7: run the soak harness and write a JSON report.

Defaults to a short sample. The real 7-day gate is:
    python3 scripts/step11_p7_soak.py --duration-hours 168 --interval-seconds 5
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.phase7.soak import run_soak

REPORT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "docs", "reports", "STEP11_P7_SOAK.json"
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Step 11 Phase 7 soak runner")
    parser.add_argument("--duration-hours", type=float, default=0.0002)
    parser.add_argument("--interval-seconds", type=float, default=0.01)
    args = parser.parse_args(argv)
    report = run_soak(args.duration_hours, args.interval_seconds)
    with open(os.path.abspath(REPORT_PATH), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(
        f"soak status={report['status']} mode={report['mode']} "
        f"cycles={report['cycles']} errors={report['errors']} "
        f"observed={report['observed_duration_seconds']}s"
    )
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
