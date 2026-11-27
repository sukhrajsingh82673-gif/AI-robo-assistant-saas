#!/usr/bin/env python3
"""Generate docs/reports/DEPARTMENT_CAPABILITY_STATUS.md deterministically from code and packs."""

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.readiness.department_status import generate_department_status_markdown


def main() -> int:
    out_path = os.path.join(REPO_ROOT, "docs", "reports", "DEPARTMENT_CAPABILITY_STATUS.md")
    md = generate_department_status_markdown(repo_root=REPO_ROOT)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"Generated {out_path} ({len(md)} bytes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
