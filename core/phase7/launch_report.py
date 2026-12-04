"""Phase 7 launch-gate report builder (reuses core.readiness.launch_gate)."""

from __future__ import annotations

import pathlib
from typing import Any, Dict

from core.readiness.launch_gate import evaluate_launch_gate, render_launch_report


def _repo_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parents[2]


def build_launch_report(repo_root: str | None = None) -> Dict[str, Any]:
    root = pathlib.Path(repo_root or _repo_root())
    result = evaluate_launch_gate(root)
    return {"result": result, "markdown": render_launch_report(result)}
