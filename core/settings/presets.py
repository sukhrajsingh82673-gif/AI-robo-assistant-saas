"""Canonical Agent Behaviour Presets, Rule 10 Model Metadata, and Legacy UI Migration Maps."""

from __future__ import annotations

from typing import Any, Dict, List

TASK_CLASSES: List[str] = [
    "planning",
    "reasoning",
    "coding",
    "summarising",
    "extraction",
    "vision",
    "embeddings",
    "chat",
]

# Single source-of-truth preset table for Low / Medium / High agent behaviour.
# Rendered both as structured reference table in Settings UI and applied to scopes.
AGENT_BEHAVIOR_PRESETS: Dict[str, Dict[str, Any]] = {
    "low": {
        "label": "Low",
        "description": "Fast, conservative execution with minimal parallelism and no self-check loops.",
        "wf_max_concurrent_agents": 2,
        "agent_self_check_rounds": 0,
        "agent_research_depth_sources": 3,
        "agent_retries_per_step": 1,
        "agent_speed_vs_quality": "speed",
        "agent_creativity_level": 0.2,
        "agent_answer_length": "brief",
        "agent_tool_breadth": "minimal",
        "ceo_autonomy_level": "Level 1 — Recommend Only",
    },
    "medium": {
        "label": "Medium",
        "description": "Balanced concurrency, validation round, and moderate research depth.",
        "wf_max_concurrent_agents": 5,
        "agent_self_check_rounds": 1,
        "agent_research_depth_sources": 8,
        "agent_retries_per_step": 2,
        "agent_speed_vs_quality": "balanced",
        "agent_creativity_level": 0.5,
        "agent_answer_length": "balanced",
        "agent_tool_breadth": "standard",
        "ceo_autonomy_level": "Level 2 — Execute With Approval",
    },
    "high": {
        "label": "High",
        "description": "Maximum concurrency, deep multi-source research, and thorough self-checks.",
        "wf_max_concurrent_agents": 10,
        "agent_self_check_rounds": 2,
        "agent_research_depth_sources": 15,
        "agent_retries_per_step": 3,
        "agent_speed_vs_quality": "quality",
        "agent_creativity_level": 0.8,
        "agent_answer_length": "detailed",
        "agent_tool_breadth": "full",
        "ceo_autonomy_level": "Level 3 — Execute Within Policy",
    },
}

PRESET_TABLE_ROWS: List[Dict[str, Any]] = [
    {"control": "Parallel agents", "key": "wf_max_concurrent_agents", "low": 2, "medium": 5, "high": 10},
    {"control": "Self-check rounds", "key": "agent_self_check_rounds", "low": 0, "medium": 1, "high": 2},
    {"control": "Research depth (sources)", "key": "agent_research_depth_sources", "low": 3, "medium": 8, "high": 15},
    {"control": "Retries per step", "key": "agent_retries_per_step", "low": 1, "medium": 2, "high": 3},
    {"control": "Speed vs quality", "key": "agent_speed_vs_quality", "low": "speed", "medium": "balanced", "high": "quality"},
    {"control": "Creativity", "key": "agent_creativity_level", "low": 0.2, "medium": 0.5, "high": 0.8},
    {"control": "Answer length", "key": "agent_answer_length", "low": "brief", "medium": "balanced", "high": "detailed"},
    {"control": "Tool breadth", "key": "agent_tool_breadth", "low": "minimal", "medium": "standard", "high": "full"},
    {"control": "Autonomy ceiling", "key": "ceo_autonomy_level", "low": "Level 1", "medium": "Level 2", "high": "Level 3"},
]

# Rule 10: Provider catalog entries carry source_url and checked_on metadata.
PROVIDER_CATALOG_METADATA: Dict[str, Dict[str, Any]] = {
    "embedded_free": {
        "name": "Embedded Free (Pollinations)",
        "cost_tier": "free",
        "local": False,
        "source_url": "https://text.pollinations.ai/models",
        "checked_on": "2026-12-13",
        "models": ["openai-fast", "openai"],
    },
    "ollama": {
        "name": "Local Ollama",
        "cost_tier": "free",
        "local": True,
        "source_url": "https://ollama.com/library",
        "checked_on": "2026-12-13",
        "models": ["qwen2.5:1.5b", "llama3.1:8b", "nomic-embed-text"],
    },
    "openrouter_free": {
        "name": "OpenRouter",
        "cost_tier": "free",
        "local": False,
        "source_url": "https://openrouter.ai/api/v1/models",
        "checked_on": "2026-12-13",
        "models": ["meta-llama/llama-3.3-70b-instruct:free", "google/gemma-3-27b-it:free"],
    },
    "gemini_free": {
        "name": "Google Gemini",
        "cost_tier": "free",
        "local": False,
        "source_url": "https://ai.google.dev/gemini-api/docs/models",
        "checked_on": "2026-12-13",
        "models": ["gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-pro"],
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "cost_tier": "paid",
        "local": False,
        "source_url": "https://docs.anthropic.com/en/docs/about-claude/models/overview",
        "checked_on": "2026-12-13",
        "models": ["claude-3-7-sonnet", "claude-3-5-sonnet", "claude-3-haiku"],
    },
    "openai_compatible": {
        "name": "OpenAI-Compatible Endpoint",
        "cost_tier": "mixed",
        "local": False,
        "source_url": "https://platform.openai.com/docs/models",
        "checked_on": "2026-12-13",
        "models": ["gpt-free-mini", "gpt-4o-mini", "gpt-4o", "gpt-5"],
    },
}

PAID_MODEL_HINTS = {
    "gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "gpt-4.1-nano",
    "gpt-5", "gpt-5-mini", "gpt-5-nano", "o1", "o1-mini", "o3", "o3-mini", "o4-mini",
    "claude-3-5-sonnet", "claude-3-7-sonnet", "claude-sonnet-4", "claude-sonnet-4-5",
    "claude-sonnet-5-5", "claude-opus-4", "claude-opus-5-5", "claude-haiku-4-5", "claude-haiku-5-5",
    "claude-3-opus", "claude-3-haiku", "gemini-1.5-pro", "gemini-2.5-pro", "grok-2-latest", "grok-3",
}

CHEAP_FALLBACK_MODEL_BY_PROVIDER: Dict[str, str] = {
    "openai_compatible": "gpt-free-mini",
    "gemini_free": "gemini-2.0-flash",
    "openrouter_free": "meta-llama/llama-3.3-70b-instruct:free",
    "ollama": "qwen2.5:1.5b",
    "embedded_free": "openai-fast",
}


def is_paid_model(provider: str, model: str) -> bool:
    """Return True if the model/provider combination is paid-only rather than free/local.

    Fails closed (returns True) for unrecognized non-local, non-free-tier models.
    """
    p = (provider or "").strip().lower()
    m = (model or "").strip().lower()
    if ":free" in m or m == "openrouter/free" or m.startswith("gpt-free") or m in ("openai-fast", "local-model"):
        return False
    if p in ("ollama", "embedded_free", "gemini_free", "openrouter_free", "groq_free", "local", "local_llama", "vllm", "llamacpp"):
        return False
    if p in ("anthropic", "openai", "xai", "google", "gemini", "openai_compatible"):
        return True
    if m in PAID_MODEL_HINTS:
        return True
    if m.startswith(("gpt-4", "gpt-5", "o1", "o3", "o4", "claude-", "grok-")):
        return True
    return True


# Mapping from legacy browser localStorage (`ura.ui.settings.v1`) keys -> Server Settings V2 keys.
UI_LEGACY_KEY_MAP: Dict[str, Dict[str, Any]] = {
    "theme": {"key": "app_theme", "scope": "user", "map": {"system": "system", "light": "light", "dark": "dark"}},
    "accent": {"key": "app_accent_color", "scope": "user"},
    "density": {"key": "acc_density", "scope": "user", "map": {"comfortable": "comfortable", "compact": "compact"}},
    "sidebar": {"key": "app_sidebar_mode", "scope": "user"},
    "textSize": {"key": "app_font_scale_pct", "scope": "user", "coerce": int},
    "reduceMotion": {"key": "app_reduced_motion", "scope": "user", "coerce": bool},
    "contrast": {"key": "app_high_contrast", "scope": "user", "coerce": bool},
    "lang": {"key": "loc_base_locale", "scope": "company"},
    "tz": {
        "key": "loc_reporting_timezone",
        "scope": "company",
        "map": {
            "auto": "UTC",
            "Asia/Kolkata": "Asia/Kolkata (IST)",
            "America/New_York": "America/New_York (EST)",
            "Europe/London": "Europe/London (GMT)",
            "Asia/Dubai": "Asia/Dubai (GST)",
            "Asia/Singapore": "Asia/Singapore (SGT)",
            "America/Los_Angeles": "America/Los_Angeles (PST)",
            "Asia/Tokyo": "Asia/Tokyo (JST)",
        },
    },
    "hour": {"key": "loc_clock_format", "scope": "company"},
    "dateFmt": {
        "key": "loc_date_format",
        "scope": "company",
        "map": {"auto": "YYYY-MM-DD", "iso": "YYYY-MM-DD", "dmy": "DD/MM/YYYY", "mdy": "MM/DD/YYYY"},
    },
    "numFmt": {
        "key": "loc_number_format",
        "scope": "company",
        "map": {
            "auto": "100,000.00 (International Standard)",
            "en-US": "100,000.00 (International Standard)",
            "en-IN": "1,00,000.00 (Indian Lakh/Crore)",
            "de-DE": "100.000,00 (Continental European)",
            "fr-FR": "100.000,00 (Continental European)",
        },
    },
    "currency": {
        "key": "comp_base_currency",
        "scope": "company",
        "map": {
            "INR": "INR (₹)",
            "USD": "USD ($)",
            "EUR": "EUR (€)",
            "GBP": "GBP (£)",
            "AED": "AED (د.إ)",
            "SGD": "SGD (S$)",
        },
    },
    "autonomy": {
        "key": "ceo_autonomy_level",
        "scope": "company",
        "map": {
            "ask": "Level 1 — Recommend Only",
            "balanced": "Level 2 — Execute With Approval",
            "auto": "Level 3 — Execute Within Policy",
        },
    },
    "payLimit": {"key": "ceo_spending_limit", "scope": "company", "coerce": int, "min": 1000},
    "hours": {"key": "ceo_working_hours", "scope": "company"},
    "tone": {"key": "ceo_answer_tone", "scope": "company"},
    "n_approvals": {"key": "notify_approvals", "scope": "company", "coerce": bool},
    "n_security": {"key": "notify_security", "scope": "company", "coerce": bool},
    "n_reports": {"key": "notify_reports", "scope": "company", "coerce": bool},
    "n_builds": {"key": "notify_builds", "scope": "company", "coerce": bool},
    "quiet": {"key": "notify_quiet_hours", "scope": "company", "coerce": bool},
    "repFreq": {"key": "rep_frequency", "scope": "company"},
    "repEmail": {"key": "rep_email", "scope": "company"},
    "repProfit": {"key": "rep_include_profit", "scope": "company", "coerce": bool},
    "repSales": {"key": "rep_include_sales", "scope": "company", "coerce": bool},
    "repSec": {"key": "rep_include_security", "scope": "company", "coerce": bool},
    "session": {"key": "sec_session_duration_hours", "scope": "company", "map": {"15m": 1, "1h": 1, "8h": 8, "never": 72}},
    "audit": {"key": "audit_retention_days", "scope": "company", "coerce": int, "min": 90},
    "region": {
        "key": "ent_data_residency_zone",
        "scope": "company",
        "map": {
            "in": "IN-Central (Mumbai)",
            "eu": "EU-West (Frankfurt)",
            "gb": "EU-West (Frankfurt)",
            "us": "US-East (Virginia)",
            "sg": "SG-East (Singapore)",
            "au": "SG-East (Singapore)",
            "ae": "IN-Central (Mumbai)",
        },
    },
    "terminalOn": {"key": "ui_show_terminal", "scope": "user", "coerce": bool},
    "hidden": {"key": "ui_hidden_nav_screens", "scope": "user"},
}
