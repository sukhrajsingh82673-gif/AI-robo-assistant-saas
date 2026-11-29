#!/usr/bin/env python3
"""Restart-safe Step 10C soak entry point."""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.step10_lifecycle import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
