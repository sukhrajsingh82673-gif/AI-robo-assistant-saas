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
    "claude-3-7-sonnet": {"max_classification": "RESTRICTED_FINANCIAL", "allows_pii": False},
    "hermes-3-llama-3.1-8b": {"max_classification": "CONFIDENTIAL_BUSINESS", "allows_pii": False},
    "local-sovereign-llm": {"max_classification": "RESTRICTED_FINANCIAL", "allows_pii": True},
}

_DEFAULT_PRICING: Dict[str, Dict[str, float]] = {
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "claude-3-5-sonnet": {"input": 3.00, "output": 15.00},
    "claude-3-7-sonnet": {"input": 3.00, "output": 15.00},
    "claude-3-haiku": {"input": 0.25, "output": 1.25},
    "gemini-1.5-pro": {"input": 3.50, "output": 10.50},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "deepseek-chat": {"input": 0.14, "output": 0.28},
    "hermes-3-llama-3.1": {"input": 0.0, "output": 0.0},
    "hermes-3-llama-3.1-8b": {"input": 0.0, "output": 0.0},
    "local-model": {"input": 0.0, "output": 0.0},
}

DEFAULT_MODEL_PROVIDER = os.environ.get("ZONATA_DEFAULT_MODEL_PROVIDER") or "NOT_CONFIGURED"
DEFAULT_MODEL_NAME = os.environ.get("ZONATA_DEFAULT_MODEL_NAME") or "NOT_CONFIGURED"
CANARY_MODEL_NAME = os.environ.get("ZONATA_CANARY_MODEL_NAME") or "NOT_CONFIGURED"
HERMES_MODEL_NAME = os.environ.get("ZONATA_HERMES_MODEL_NAME", "hermes-3-llama-3.1-8b")

# Older call sites and docs used the short Hermes name; resolve it to the
# canonical registry id so pricing and policy lookups do not miss.
MODEL_ALIASES: Dict[str, str] = {
    "hermes-3-llama-3.1": "hermes-3-llama-3.1-8b",
    "gemini-1.5-flash-latest": "gemini-1.5-flash",
}


def resolve_model_id(name: str) -> str:
    """Return the canonical registry id for a model name or alias."""
    return MODEL_ALIASES.get(str(name or "").strip(), str(name or "").strip())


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
    provider = os.environ.get("ZONATA_DEFAULT_MODEL_PROVIDER") or DEFAULT_MODEL_PROVIDER or "NOT_CONFIGURED"
    model = os.environ.get("ZONATA_DEFAULT_MODEL_NAME") or DEFAULT_MODEL_NAME or "NOT_CONFIGURED"
    return {"provider": provider, "model": model}


def registry_snapshot() -> Dict[str, Any]:
    """Read-only registry view: approved models, pricing, defaults, aliases.

    Contains no credentials or endpoints; safe to return to an authenticated
    client. Every entry carries ``source_url`` and ``checked_on`` and reports
    ``UNVERIFIED`` if either is absent.
    """
    approved = approved_enterprise_models()
    pricing = model_pricing()
    models: Dict[str, Dict[str, Any]] = {}
    for name, config in approved.items():
        source_url = config.get("source_url")
        checked_on = config.get("checked_on")
        models[name] = {
            "approved": True,
            "max_classification": config.get("max_classification"),
            "allows_pii": bool(config.get("allows_pii")),
            "pricing": pricing.get(name),
            "source_url": source_url,
            "checked_on": checked_on,
            "verification_status": "VERIFIED" if (source_url and checked_on) else "UNVERIFIED",
        }
    for name, price in pricing.items():
        if name not in models:
            models[name] = {
                "approved": False,
                "max_classification": None,
                "allows_pii": None,
                "pricing": price,
                "source_url": None,
                "checked_on": None,
                "verification_status": "UNVERIFIED",
            }
    canary = os.environ.get("ZONATA_CANARY_MODEL_NAME") or CANARY_MODEL_NAME or "NOT_CONFIGURED"

    # Overlay live synced catalogue entries from DB so /api/models reflects current catalogue & retired status
    try:
        from core.llm.catalogue_sync import list_catalogue_models
        from core.db import get_current_tenant_id
        live_rows = list_catalogue_models(include_retired=True, tenant_id=get_current_tenant_id() or "tnt_primary")
        for lr in live_rows:
            mid = lr["model_id"]
            src = lr.get("source_url") or None
            chk = lr.get("checked_on") or None
            models[mid] = {
                "approved": lr.get("status") == "ACTIVE",
                "provider": lr.get("provider"),
                "is_free": bool(lr.get("is_free")),
                "status": lr.get("status", "ACTIVE"),
                "context_length": int(lr.get("context_length") or 0),
                "max_classification": "TEST_ONLY" if lr.get("is_free") else "CONFIDENTIAL_BUSINESS",
                "allows_pii": False,
                "pricing": {
                    "input": float(lr.get("prompt_price_per_m") or 0.0),
                    "output": float(lr.get("completion_price_per_m") or 0.0),
                },
                "supported_parameters": lr.get("supported_parameters") or [],
                "capabilities": lr.get("capabilities") or {},
                "source_url": src,
                "checked_on": chk,
                "verification_status": "VERIFIED" if (src and chk) else "UNVERIFIED",
            }
    except Exception:
        pass

    return {
        "default": default_model_policy(),
        "canary": canary,
        "models": models,
        "aliases": dict(MODEL_ALIASES),
    }


__all__ = [
    "CANARY_MODEL_NAME",
    "DEFAULT_MODEL_NAME",
    "DEFAULT_MODEL_PROVIDER",
    "HERMES_MODEL_NAME",
    "MODEL_ALIASES",
    "approved_enterprise_models",
    "default_model_policy",
    "model_pricing",
    "registry_snapshot",
    "resolve_model_id",
]
