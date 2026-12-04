"""Central model catalog for model IDs and pricing (Phase-level F9 hardening).

Model identifiers and per-1M-token prices must not be scattered as literals
across the codebase. They live here and can be overridden per deployment via
environment variables, so no call site hardcodes a vendor model name.

Environment overrides (JSON):
- ``ZONATA_DEFAULT_MODEL_PROVIDER`` / ``ZONATA_DEFAULT_MODEL_NAME``
- ``ZONATA_CANARY_MODEL_NAME``
- ``ZONATA_APPROVED_MODELS_JSON`` (mapping name -> {max_classification, allows_pii})
- ``ZONATA_MODEL_PRICING_JSON`` (mapping name -> {input, output})
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict

_DEFAULT_APPROVED_MODELS: Dict[str, Dict[str, Any]] = {
    "claude-3-5-sonnet": {"max_classification": "RESTRICTED_FINANCIAL", "allows_pii": False},
    "gemini-1.5-pro": {"max_classification": "RESTRICTED_FINANCIAL", "allows_pii": False},
    "gpt-4o": {"max_classification": "CONFIDENTIAL_BUSINESS", "allows_pii": False},
    "local-sovereign-llm": {"max_classification": "RESTRICTED_FINANCIAL", "allows_pii": True},
}

_DEFAULT_PRICING: Dict[str, Dict[str, float]] = {
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "claude-3-5-sonnet": {"input": 3.00, "output": 15.00},
    "claude-3-haiku": {"input": 0.25, "output": 1.25},
    "gemini-1.5-pro": {"input": 3.50, "output": 10.50},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "deepseek-chat": {"input": 0.14, "output": 0.28},
    "hermes-3-llama-3.1": {"input": 0.0, "output": 0.0},
    "local-model": {"input": 0.0, "output": 0.0},
}

DEFAULT_MODEL_PROVIDER = os.environ.get("ZONATA_DEFAULT_MODEL_PROVIDER", "gemini")
DEFAULT_MODEL_NAME = os.environ.get("ZONATA_DEFAULT_MODEL_NAME", "gemini-1.5-flash")
CANARY_MODEL_NAME = os.environ.get("ZONATA_CANARY_MODEL_NAME", "claude-3-5-sonnet")


def _env_json(name: str, default: Dict[str, Any]) -> Dict[str, Any]:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return parsed if isinstance(parsed, dict) else default


def approved_enterprise_models() -> Dict[str, Dict[str, Any]]:
    data = _env_json("ZONATA_APPROVED_MODELS_JSON", _DEFAULT_APPROVED_MODELS)
    return {name: dict(config) for name, config in data.items()}


def model_pricing() -> Dict[str, Dict[str, float]]:
    data = _env_json("ZONATA_MODEL_PRICING_JSON", _DEFAULT_PRICING)
    return {name: dict(prices) for name, prices in data.items()}


def default_model_policy() -> Dict[str, str]:
    return {"provider": DEFAULT_MODEL_PROVIDER, "model": DEFAULT_MODEL_NAME}


__all__ = [
    "CANARY_MODEL_NAME",
    "DEFAULT_MODEL_NAME",
    "DEFAULT_MODEL_PROVIDER",
    "approved_enterprise_models",
    "default_model_policy",
    "model_pricing",
]
