"""Step 12 Phase 6 — launch-gate truth and completion documentation."""

from __future__ import annotations

import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def test_gate_artifact_is_honest():
    gate = json.loads(
        (REPO_ROOT / "docs" / "reports" / "STEP11_P7_LAUNCH_GATE.json").read_text(encoding="utf-8")
    )
    assert gate["status"] in {"READY", "NOT_READY"}
    if gate["status"] == "NOT_READY":
        assert gate["go_emitted"] is False
        assert len(gate["blockers"]) > 0
    if gate["status"] == "READY":
        assert gate["go_emitted"] is True


def test_launch_gate_endpoint_is_wired():
    source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert '"/api/launch-gate"' in source
    assert "STEP11_P7_LAUNCH_GATE.json" in source
    assert "blockers_count" in source


def test_completion_doc_covers_all_builder_phases():
    text = (REPO_ROOT / "docs" / "reports" / "STEP12_COMPLETION.md").read_text(encoding="utf-8")
    for marker in ("Phase 0", "Phase 1", "Phase 2", "Phase 3", "Phase 4", "Phase 5", "Phase 6"):
        assert marker in text
    assert "NOT_READY" in text
    assert "Owner-only actions" in text


def test_completion_doc_does_not_claim_a_fake_launch():
    text = (REPO_ROOT / "docs" / "reports" / "STEP12_COMPLETION.md").read_text(encoding="utf-8").lower()
    assert "not_ready" in text
    assert "verdict:** `ready`" not in text
    assert "go_emitted\": true" not in text
