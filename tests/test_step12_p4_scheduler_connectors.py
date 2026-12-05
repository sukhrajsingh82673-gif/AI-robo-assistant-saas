"""Step 12 Phase 4 — scheduler truth and connector truth."""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.baseline.scheduler import scheduler_status
from core.connectors import ConnectorRegistry


def test_scheduler_status_is_not_enabled_by_default(monkeypatch):
    monkeypatch.delenv("ZONATA_SCHEDULER_ENABLED", raising=False)
    status = scheduler_status()
    assert status["enabled"] is False
    assert status["state"] == "NOT_ENABLED"
    assert status["jobs_total"] >= 0
    assert isinstance(status["job_counts"], dict)


def test_scheduler_status_reflects_enabled_flag(monkeypatch):
    monkeypatch.setenv("ZONATA_SCHEDULER_ENABLED", "1")
    status = scheduler_status()
    assert status["enabled"] is True
    assert status["state"] == "ENABLED"


def test_connector_probe_is_not_configured_without_prereqs(monkeypatch):
    for name in ("TWENTY_CRM_URL", "TWENTY_CRM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    probe = ConnectorRegistry().probe_provider("twenty_crm").to_dict()
    assert probe["status"] == "NOT_CONFIGURED"
    assert "TWENTY_CRM_URL" in probe["metadata"]["missing"]


def test_connector_registry_lists_real_adapters():
    connectors = ConnectorRegistry().list_connectors()
    ids = {item["id"] for item in connectors}
    assert {"twenty_crm", "chatwoot", "erpnext"}.issubset(ids)
    assert all("qualification_status" in item for item in connectors)


def test_scheduler_and_connector_endpoints_are_wired():
    source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert '"/api/scheduler/status"' in source
    assert '"/api/connectors/status"' in source
