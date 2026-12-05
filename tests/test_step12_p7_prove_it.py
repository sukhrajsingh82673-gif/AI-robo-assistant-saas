"""Step 12 Phase 7 — prove-it artifact and CI wiring."""

from __future__ import annotations

import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def test_prove_it_script_exists():
    script = REPO_ROOT / "scripts" / "step12_prove_it.py"
    assert script.exists()
    text = script.read_text(encoding="utf-8")
    assert "check_generated_reports_fresh.py" in text
    assert "check_deploy_drift.py" in text


def test_prove_it_artifact_is_honest():
    artifact = REPO_ROOT / "artifacts" / "step12_prove_it.json"
    assert artifact.exists(), "run scripts/step12_prove_it.py"
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert data["status"] in {"PASS", "FAIL"}
    assert data["launch_verdict"] in {"READY", "NOT_READY", "UNKNOWN"}
    assert data["checks"]
    if data["launch_verdict"] == "NOT_READY":
        assert data["go_emitted"] is False


def test_prove_it_ci_job_is_wired():
    workflow = (REPO_ROOT / ".github" / "workflows" / "ci-step12.yml").read_text(encoding="utf-8")
    assert "phase7-prove-it" in workflow
    assert "scripts/step12_prove_it.py" in workflow
    assert "artifacts/step12_prove_it.json" in workflow
