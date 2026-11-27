#!/usr/bin/env python3
"""Generate docs/reports/GAP_REGISTER.md deterministically from repository data sources."""

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.readiness.gap_register import generate_gap_register_markdown


def main() -> int:
    out_path = os.path.join(REPO_ROOT, "docs", "reports", "GAP_REGISTER.md")
    md = generate_gap_register_markdown(repo_root=REPO_ROOT)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"Generated {out_path} ({len(md)} bytes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
