"""Step 12 Phase 3 — owner cockpit API and honest status contracts."""

from __future__ import annotations

import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.cockpit.status import live_llm_status, model_summary


def test_live_llm_status_unverified_without_artifact(tmp_path):
    result = live_llm_status(repo_root=str(tmp_path))
    assert result["status"] == "UNVERIFIED"
    assert "reason" in result


def test_live_llm_status_reads_artifact_and_drops_unknown_fields(tmp_path):
    reports = tmp_path / "docs" / "reports"
    reports.mkdir(parents=True)
    (reports / "LIVE_LLM_PROOF.json").write_text(
        json.dumps({
            "status": "VERIFIED",
            "provider": "openai",
            "model": "gpt-4o",
            "latency_ms": 12.5,
            "api_key": "should-not-surface",
        }),
        encoding="utf-8",
    )
    result = live_llm_status(repo_root=str(tmp_path))
    assert result["status"] == "VERIFIED"
    assert result["provider"] == "openai"
    assert "api_key" not in result


def test_committed_live_llm_artifact_is_honest():
    data = json.loads((REPO_ROOT / "docs" / "reports" / "LIVE_LLM_PROOF.json").read_text(encoding="utf-8"))
    assert data["status"] in {"VERIFIED", "UNVERIFIED", "FAILED"}


def test_model_summary_counts():
    summary = model_summary()
    assert summary["model_count"] >= summary["approved_count"] >= 1
    assert summary["default"]["model"]


def test_cockpit_endpoints_are_wired():
    source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert '"/api/cockpit"' in source
    assert '"/api/cockpit/latest"' in source
    assert "OwnerCockpit" in source
    assert "live_llm_status" in source


def test_owner_cockpit_snapshot_has_required_keys():
    from core.cockpit.service import OwnerCockpit

    snapshot = OwnerCockpit(tenant_id="tnt_step12_p3", company_id="cmp_step12_p3").build_snapshot()
    for key in ("snapshot_id", "tenant_id", "company_id", "kpis", "risks", "decisions"):
        assert key in snapshot
