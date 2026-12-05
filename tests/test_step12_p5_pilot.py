"""Step 12 Phase 5 — pilot readiness: cap, SMTP, OAuth, browser."""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.pilot_readiness import pilot_readiness


def test_pilot_cap_defaults_to_three(monkeypatch):
    monkeypatch.delenv("ZONATA_PUBLIC_GA_MODE", raising=False)
    monkeypatch.delenv("ZONATA_RESTRICTED_PILOT_MODE", raising=False)
    monkeypatch.delenv("MAX_DESIGN_PARTNER_ORGS", raising=False)
    readiness = pilot_readiness()
    assert readiness["release_scope"] == "RESTRICTED_PILOT"
    assert readiness["pilot"]["max_orgs"] == 3
    assert readiness["pilot"]["mode"] is True


def test_pilot_cap_env_override(monkeypatch):
    monkeypatch.setenv("MAX_DESIGN_PARTNER_ORGS", "5")
    assert pilot_readiness()["pilot"]["max_orgs"] == 5


def test_smtp_is_honest(monkeypatch):
    monkeypatch.delenv("ZONATA_SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert pilot_readiness()["smtp"]["configured"] is False

    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    assert pilot_readiness()["smtp"]["configured"] is True


def test_oauth_is_honest(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    result = pilot_readiness()
    assert result["oauth"]["google_configured"] is False
    assert result["oauth"]["mode"] == "PASSWORD_ONLY"

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    result = pilot_readiness()
    assert result["oauth"]["google_configured"] is True
    assert result["oauth"]["mode"] == "GOOGLE"


def test_browser_status_is_honest():
    browser = pilot_readiness()["browser"]
    assert browser["status"] in {
        "OK",
        "SANDBOX",
        "NOT_CONFIGURED",
        "NOT_IMPLEMENTED",
        "DEGRADED",
        "FAILED",
        "ACCEPTED_BY_PROVIDER",
    }
    assert browser["available"] == (browser["status"] == "OK")


def test_pilot_readiness_endpoint_is_wired():
    source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert '"/api/pilot/readiness"' in source
    assert "pilot_readiness" in source
