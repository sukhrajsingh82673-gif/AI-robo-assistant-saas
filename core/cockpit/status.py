"""Read-only status helpers for the owner cockpit.

These never make a network call. The live LLM status comes from the proof
artifact produced by ``scripts/live_llm_probe.py``; if it is missing the honest
answer is ``UNVERIFIED``.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any, Dict, Optional

_STATUS_FIELDS = (
    "status",
    "provider",
    "model",
    "checked_at",
    "latency_ms",
    "reason",
    "detail",
    "response_excerpt",
)


def live_llm_status(repo_root: Optional[str] = None) -> Dict[str, Any]:
    root = pathlib.Path(repo_root) if repo_root else pathlib.Path(__file__).resolve().parents[2]
    artifact = root / "docs" / "reports" / "LIVE_LLM_PROOF.json"
    if not artifact.exists():
        return {"status": "UNVERIFIED", "reason": "no live proof artifact yet"}
    try:
        data = json.loads(artifact.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "UNVERIFIED", "reason": "live proof artifact unreadable"}
    if not isinstance(data, dict):
        return {"status": "UNVERIFIED", "reason": "live proof artifact malformed"}
    return {key: data[key] for key in _STATUS_FIELDS if key in data}


def model_summary() -> Dict[str, Any]:
    from core.model_catalog import registry_snapshot

    snapshot = registry_snapshot()
    models = snapshot.get("models") or {}
    approved = [name for name, info in models.items() if info.get("approved")]
    return {
        "default": snapshot.get("default"),
        "canary": snapshot.get("canary"),
        "model_count": len(models),
        "approved_count": len(approved),
    }


__all__ = ["live_llm_status", "model_summary"]
