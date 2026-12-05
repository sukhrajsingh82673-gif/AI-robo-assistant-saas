"""Final Phase 0 stability regressions: A1-A4 (A5 lives in the runtime suites)."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def _test_env() -> dict:
    env = dict(os.environ)
    env["ZONATA_TEST_MODE"] = "1"
    env["ZONATA_DB_DIALECT"] = "sqlite"
    env.pop("KMS_MASTER_KEY", None)
    env.pop("ZONATA_A2A_SIGNING_KEY", None)
    return env


def test_a1_api_server_imports_from_a_clean_process():
    """A1: cold import of api_server must not hit the ports/registry cycle."""
    proc = subprocess.run(
        [sys.executable, "-c", "import api_server"],
        cwd=str(REPO_ROOT),
        env=_test_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-1200:]


def test_a2_agent_skill_registry_lists_skills():
    from core.operating_skills import AgentSkillRegistry

    registry = AgentSkillRegistry("tnt_p0", "comp_p0")
    skills = registry.list_skills()
    assert isinstance(skills, list)


def test_a3_unhandled_error_payload_is_json_500_without_detail():
    import api_server

    captured = {}

    class FakeHandler:
        _request_id = "req_p0test"
        _response_started = False

        def _send_json(self, data, status=200, headers=None):
            captured["data"] = data
            captured["status"] = status

    api_server.RoboAssistantRequestHandler._safe_internal_error(
        FakeHandler(), ValueError("secret internal detail")
    )
    assert captured["status"] == 500
    assert captured["data"]["code"] == "INTERNAL_ERROR"
    assert captured["data"]["request_id"] == "req_p0test"
    assert "secret internal detail" not in json.dumps(captured["data"])


def test_a4_agent_card_without_signing_key_returns_503(monkeypatch):
    import api_server

    monkeypatch.delenv("KMS_MASTER_KEY", raising=False)
    monkeypatch.delenv("ZONATA_A2A_SIGNING_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.delenv("ZONATA_TEST_MODE", raising=False)

    handler = object.__new__(api_server.RoboAssistantRequestHandler)
    payload, status = handler._a2a_card_response("localhost:8080", "http")
    assert status == 503
    assert payload["code"] == "NOT_CONFIGURED"
    assert "signing" not in json.dumps(payload).lower() or "not configured" in json.dumps(payload).lower()
