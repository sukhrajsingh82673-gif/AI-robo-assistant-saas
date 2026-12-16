"""Checked OpenRouter & Provider Reference Constants (Prompt 04, Rule 10).

Every operational limit and privacy fact carries its ``source_url`` and
``checked_on`` verification date from live inspection.
"""

from __future__ import annotations

from typing import Any, Dict

CHECKED_ON = "2026-12-16"

OPENROUTER_FACTS: Dict[str, Any] = {
    "free_variant_suffix": ":free",
    "free_models_router_id": "openrouter/free",
    "free_models_guide_url": "https://openrouter.ai/docs/guides/routing/model-variants/free",
    "free_rpm_limit": 20,
    "free_daily_limit_under_10_credits": 50,
    "free_daily_limit_10_plus_credits": 1000,
    "limits_reference_url": "https://openrouter.ai/docs/api/reference/limits",
    "faq_privacy_url": "https://openrouter.ai/docs/faq",
    "models_endpoint_url": "https://openrouter.ai/api/v1/models",
    "key_endpoint_url": "https://openrouter.ai/api/v1/key",
    "free_confidentiality_tier": "NON_CONFIDENTIAL",
    "checked_on": CHECKED_ON,
}

PROVIDER_CONFIDENTIALITY_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "ollama": {
        "confidentiality_tier": "LOCAL",
        "allows_real_data": True,
        "source_url": "https://ollama.com",
        "checked_on": CHECKED_ON,
    },
    "local": {
        "confidentiality_tier": "LOCAL",
        "allows_real_data": True,
        "source_url": "local://sovereign",
        "checked_on": CHECKED_ON,
    },
    "vllm": {
        "confidentiality_tier": "LOCAL",
        "allows_real_data": True,
        "source_url": "https://docs.vllm.ai",
        "checked_on": CHECKED_ON,
    },
    "llamacpp": {
        "confidentiality_tier": "LOCAL",
        "allows_real_data": True,
        "source_url": "https://github.com/ggerganov/llama.cpp",
        "checked_on": CHECKED_ON,
    },
    "openrouter_free": {
        "confidentiality_tier": "NON_CONFIDENTIAL",
        "allows_real_data": False,
        "source_url": "https://openrouter.ai/docs/faq",
        "checked_on": CHECKED_ON,
    },
    "openrouter": {
        "confidentiality_tier": "NON_CONFIDENTIAL",
        "allows_real_data": False,
        "source_url": "https://openrouter.ai/docs/faq",
        "checked_on": CHECKED_ON,
    },
    "embedded_free": {
        "confidentiality_tier": "NON_CONFIDENTIAL",
        "allows_real_data": False,
        "source_url": "https://text.pollinations.ai/models",
        "checked_on": CHECKED_ON,
    },
    "gemini_free": {
        "confidentiality_tier": "NON_CONFIDENTIAL",
        "allows_real_data": False,
        "source_url": "https://ai.google.dev/gemini-api/terms",
        "checked_on": CHECKED_ON,
    },
    "groq_free": {
        "confidentiality_tier": "NON_CONFIDENTIAL",
        "allows_real_data": False,
        "source_url": "https://console.groq.com/docs/legal",
        "checked_on": CHECKED_ON,
    },
    "anthropic": {
        "confidentiality_tier": "CONFIDENTIAL_NO_TRAINING",
        "allows_real_data": True,
        "source_url": "https://www.anthropic.com/legal/commercial-terms",
        "checked_on": CHECKED_ON,
    },
    "openai": {
        "confidentiality_tier": "CONFIDENTIAL_NO_TRAINING",
        "allows_real_data": True,
        "source_url": "https://openai.com/policies/business-terms",
        "checked_on": CHECKED_ON,
    },
    "openai_compatible": {
        "confidentiality_tier": "CONFIDENTIAL_NO_TRAINING",
        "allows_real_data": True,
        "source_url": "https://platform.openai.com/docs/models",
        "checked_on": CHECKED_ON,
    },
}

TASK_CAPABILITY_REQUIREMENTS: Dict[str, str] = {
    "planning": "tools",
    "reasoning": "reasoning",
    "coding": "tools",
    "summarising": "text",
    "extraction": "json_mode",
    "vision": "vision",
    "embeddings": "embeddings",
    "chat": "text",
}
