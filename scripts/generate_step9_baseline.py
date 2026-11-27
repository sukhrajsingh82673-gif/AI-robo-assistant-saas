#!/usr/bin/env python3
"""Generate docs/baselines/STEP1-9_BASELINE.json from Steps 1-9 consolidated baseline."""

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.readiness.preservation import generate_step1_9_baseline


def main() -> int:
    manifest = generate_step1_9_baseline(repo_root=REPO_ROOT)
    print(f"Generated STEP1-9_BASELINE.json with {manifest['file_count']} files anchored at {manifest['tag']} ({manifest['commit']}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
