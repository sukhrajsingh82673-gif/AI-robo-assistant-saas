"""Step 12 Phase 2 — model registry + live LLM probe contracts."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.llm.live_probe import run_live_probe
from core.model_catalog import (
    HERMES_MODEL_NAME,
    registry_snapshot,
    resolve_model_id,
)


def test_registry_snapshot_has_defaults_pricing_and_no_secrets():
    snapshot = registry_snapshot()

    assert snapshot["default"]["provider"] == "NOT_CONFIGURED"
    assert snapshot["default"]["model"] == "NOT_CONFIGURED"
    assert snapshot["canary"] == "NOT_CONFIGURED"
    for info in snapshot["models"].values():
        assert "source_url" in info
        assert "checked_on" in info
        if not info["source_url"] or not info["checked_on"]:
            assert info["verification_status"] == "UNVERIFIED"
    assert "hermes-3-llama-3.1-8b" in snapshot["models"]
    assert snapshot["models"]["gpt-4o"]["pricing"]["input"] > 0

    serialized = json.dumps(snapshot).lower()
    for forbidden in ("api_key", "secret", "token", "password", "credential"):
        assert forbidden not in serialized


def test_resolve_model_id_alias():
    assert resolve_model_id("hermes-3-llama-3.1") == "hermes-3-llama-3.1-8b"
    assert resolve_model_id("gpt-4o") == "gpt-4o"
    assert HERMES_MODEL_NAME == "hermes-3-llama-3.1-8b"


def test_live_probe_unverified_without_credentials():
    result = run_live_probe(env={})
    assert result["status"] == "UNVERIFIED"
    assert result["latency_ms"] is None
    assert "no API key or endpoint" in result["reason"]


def test_live_probe_verified_with_transport():
    seen = {}

    def transport(provider, model, prompt):
        seen.update(provider=provider, model=model, prompt=prompt)
        return "pong"

    result = run_live_probe(provider="openai", model="gpt-4o", transport=transport, env={})
    assert result["status"] == "VERIFIED"
    assert result["latency_ms"] is not None
    assert seen["model"] == "gpt-4o"


def test_live_probe_failed_transport_does_not_leak_key():
    def transport(provider, model, prompt):
        raise RuntimeError("boom sk-secret-123")

    result = run_live_probe(
        provider="openai",
        model="gpt-4o",
        transport=transport,
        env={"OPENAI_API_KEY": "sk-secret-123"},
    )
    assert result["status"] == "FAILED"
    assert "sk-secret-123" not in json.dumps(result)
    assert "[REDACTED]" in result["detail"]


def test_models_endpoint_is_wired():
    source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert 'if path == "/api/models":' in source
    assert "registry_snapshot" in source
