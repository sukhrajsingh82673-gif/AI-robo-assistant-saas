"""Step 12 Phase 1 acceptance: /readyz reports worker reachability honestly."""

from core.baseline.health import check_readiness


def _workers(payload):
    return payload["checks"]["workers"]


def test_workers_default_to_not_configured(monkeypatch):
    for var in ("ZONATA_AGENT_WORKER_URL", "ZONATA_BROWSER_WORKER_URL", "ZONATA_EMBEDDED_WORKER"):
        monkeypatch.delenv(var, raising=False)
    _, payload = check_readiness()
    workers = _workers(payload)
    assert workers["agent_worker"]["status"] == "NOT_CONFIGURED"
    assert workers["browser_worker"]["status"] == "NOT_CONFIGURED"
    assert workers["embedded_worker"]["status"] == "NOT_CONFIGURED"


def test_embedded_worker_is_reported(monkeypatch):
    monkeypatch.setenv("ZONATA_EMBEDDED_WORKER", "1")
    _, payload = check_readiness()
    assert _workers(payload)["embedded_worker"]["status"] == "EMBEDDED"


def test_unreachable_configured_worker_is_not_healthy(monkeypatch):
    monkeypatch.setenv("ZONATA_AGENT_WORKER_URL", "http://127.0.0.1:9")
    code, payload = check_readiness()
    assert _workers(payload)["agent_worker"]["status"] == "UNREACHABLE"
    assert code == 503
