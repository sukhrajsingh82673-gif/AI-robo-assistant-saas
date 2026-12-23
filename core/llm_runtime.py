"""
ZONATA / RoboAssistant — Governed LLM Runtime
=============================================================
A single, production-safe entry point for every cognitive call in the
platform.  It is deliberately dependency-free (stdlib only) so it can run
on the free tier and inside restricted containers.

Provider resolution order (default ``embedded_free``):

  1. ``ollama``            — local, fully embedded, zero cost, zero data egress.
  2. ``embedded_free``     — keyless free OpenAI-compatible endpoint
                             (Pollinations, ``gpt-oss-20b``). This makes the
                             product intelligent out of the box with **no
                             paid key and no configuration**.
  3. ``gemini_free``       — Google AI Studio free tier (owner supplies key).
  4. ``groq_free``         — Groq free tier (owner supplies key).
  5. ``openrouter_free``   — OpenRouter free models (owner supplies key).
  6. ``openai_compatible`` — any OpenAI-compatible endpoint (LM Studio, vLLM,
                             Together, DeepSeek, etc.).
  7. ``deterministic``     — last-resort rule engine. Clearly labelled as
                             degraded; never presented as model output.

Owner overrides live in Enterprise Settings → AI Models & Providers and are
resolved per tenant/company, falling back to environment variables.

Invariants
----------
* Never raise: every failure degrades gracefully and is reported.
* Never claim a model answered when the deterministic fallback did.
* Never persist or log credentials.
* DLP inspection happens before dispatch (via the existing firewall hooks).
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Type

from core.llm.openrouter_facts import OPENROUTER_FACTS
from core.llm.rate_limit import (
    consume_rate_slot,
    enqueue_deferred_chat,
    redact_secret_values,
)
from core.llm.typed_output import LLMOutputValidationError, parse_and_validate

DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:1.5b"
DEFAULT_FREE_BASE = "https://text.pollinations.ai/openai"
DEFAULT_FREE_MODEL = "openai-fast"
DEFAULT_GEMINI_MODEL = "gemini-2.0-flash"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_OPENROUTER_MODEL = "meta-llama/llama-3.3-70b-instruct:free"

_PRIMARY_PROVIDER_ALIASES = {
    "embedded free (zero-config)": "embedded_free",
    "local self-hosted (ollama / vllm)": "ollama",
    "google ai studio (free tier)": "gemini_free",
    "groq (free tier)": "groq_free",
    "openrouter (free models)": "openrouter_free",
    "custom openai-compatible endpoint": "openai_compatible",
}

_NON_CHAT_MARKERS = (
    "••", "REPLACE_WITH", "your-api-key", "changeme", "example",
)


def is_openrouter_free_model_id(model_id: str) -> bool:
    """True only for `:free` variants or the `openrouter/free` router."""
    m = str(model_id or "").strip().lower()
    if not m:
        return False
    return m == OPENROUTER_FACTS["free_models_router_id"] or m.endswith(OPENROUTER_FACTS["free_variant_suffix"])


def filter_free_only_models(models: List[str], provider: str = "openrouter_free") -> List[str]:
    """Strictly filter fallback/model candidates to free-only models (D3 guard)."""
    from core.settings.presets import is_paid_model

    p_low = str(provider or "").strip().lower()
    out: List[str] = []
    seen = set()
    for raw in models or []:
        m = str(raw or "").strip()
        if not m or m in seen:
            continue
        if p_low.startswith("openrouter"):
            if not is_openrouter_free_model_id(m):
                continue
        elif is_paid_model(p_low, m):
            continue
        seen.add(m)
        out.append(m)
    return out


@dataclass
class LLMResult:
    content: str
    provider: str
    model: str
    degraded: bool = False
    error: Optional[str] = None
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: Optional[str] = None
    attempts: List[Dict[str, Any]] = field(default_factory=list)
    requested_max_tokens: int = 0
    task_class: str = "chat"
    downgraded: bool = False
    downgrade_reason: str = ""
    remaining_quota: Optional[Dict[str, Any]] = None
    code: Optional[str] = None
    thinking_tokens: int = 0
    thinking_budget: int = 0
    thinking_stages: List[str] = field(default_factory=list)
    thinking_skipped_reason: str = ""
    queued: bool = False
    queue_id: Optional[str] = None
    status: str = ""
    reset_at: Optional[float] = None

    @property
    def ok(self) -> bool:
        return (not self.degraded) and (not self.error) and (bool(self.content) or self.queued)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "provider": self.provider,
            "model": self.model,
            "degraded": self.degraded,
            "error": self.error,
            "code": self.code,
            "latency_ms": round(self.latency_ms, 1),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "requested_max_tokens": self.requested_max_tokens,
            "task_class": self.task_class,
            "downgraded": self.downgraded,
            "downgrade_reason": self.downgrade_reason,
            "remaining_quota": self.remaining_quota,
            "finish_reason": self.finish_reason,
            "attempts": self.attempts,
            "thinking_tokens": self.thinking_tokens,
            "thinking_budget": self.thinking_budget,
            "thinking_stages": self.thinking_stages,
            "thinking_skipped_reason": self.thinking_skipped_reason,
            "queued": self.queued,
            "queue_id": self.queue_id,
            "status": self.status,
            "reset_at": self.reset_at,
        }


def _is_real_secret(value: Any) -> bool:
    if not value or not isinstance(value, str):
        return False
    v = value.strip()
    if len(v) < 8:
        return False
    return not any(marker.lower() in v.lower() for marker in _NON_CHAT_MARKERS)


def _post_json_meta(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 45.0,
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "ZONATA-LLM-Runtime/1.0")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        resp_headers = {str(k).lower(): str(v) for k, v in resp.headers.items()} if resp.headers else {}
    return (json.loads(raw) if raw.strip() else {}), resp_headers


def _post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None,
               timeout: float = 45.0) -> Dict[str, Any]:
    data, _ = _post_json_meta(url, payload, headers=headers, timeout=timeout)
    return data


def _get_json(url: str, timeout: float = 2.0) -> Dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "ZONATA-LLM-Runtime/1.0")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Best-effort extraction of the first JSON object from model output."""
    if not text:
        return None
    text = text.strip()
    # Strip fenced code blocks if present.
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start:i + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict):
                            return parsed
                    except Exception:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


class LLMRuntime:
    """Governed, multi-provider LLM gateway with graceful degradation."""

    def __init__(self) -> None:
        self._health_cache: Dict[str, Tuple[float, bool, str]] = {}
        self._health_ttl = 30.0
        # Response cache: free tiers are rate limited, and identical governance
        # questions are common. Cache by (provider, model, messages, system).
        self._response_cache: Dict[str, Tuple[float, LLMResult]] = {}
        self._cache_ttl = 900.0
        # Anonymous keyless providers allow roughly one reply per 30s per IP.
        self._free_cooldown = 31.0
        self._last_free_call = 0.0
        self._free_lock = __import__("threading").Lock()

    @staticmethod
    def _cache_key(provider: str, model: str, msgs: List[Dict[str, str]], system: Optional[str]) -> str:
        import hashlib
        blob = json.dumps({"p": provider, "m": model, "s": system or "", "msgs": msgs}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _cache_get(self, key: str) -> Optional[LLMResult]:
        hit = self._response_cache.get(key)
        if not hit:
            return None
        ts, res = hit
        if time.time() - ts > self._cache_ttl:
            self._response_cache.pop(key, None)
            return None
        return res

    def _cache_put(self, key: str, res: LLMResult) -> None:
        if len(self._response_cache) > 512:
            self._response_cache.clear()
        self._response_cache[key] = (time.time(), res)

    @staticmethod
    def _is_staging_or_prod() -> bool:
        env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
        return (
            env in ("staging", "production", "prod")
            or os.environ.get("ZONATA_STRICT_AUTH") == "1"
            or os.environ.get("ZONATA_PRODUCTION") == "1"
        )

    uses_unified_gateway: bool = True

    # ------------------------------------------------------------------ config
    @staticmethod
    def _v2_eff(
        key: str,
        default: Any = None,
        *,
        tenant_id: str = "tnt_primary",
        company_id: str = "comp_primary",
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        user_id: Optional[str] = None,
        conn: Optional[Any] = None,
    ) -> Any:
        from core.settings.errors import SettingsLookupError

        _STRICT_FAIL_CLOSED_DEFAULTS: Dict[str, Any] = {
            "ai_master_enablement": False,
            "ai_free_models_only": True,
            "ai_model_cost_mode": "free_only",
            "ai_tenant_data_class": "REAL",
            "ai_prompt_injection_guard": True,
            "priv_ai_training_zero_retention": True,
            "ai_cost_cap_per_turn_usd": 0.0,
            "usage_daily_token_cap_agent": 0,
            "usage_daily_token_cap_department": 0,
            "usage_daily_token_cap_company": 0,
            "usage_monthly_token_cap": 0,
        }
        try:
            from core.settings.service import settings_v2_service
            val = settings_v2_service.resolve_runtime_value(
                key,
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
                user_id=user_id,
                default=None,
                conn=conn,
            )
            if val is not None:
                return val
        except SettingsLookupError:
            if key in _STRICT_FAIL_CLOSED_DEFAULTS:
                return _STRICT_FAIL_CLOSED_DEFAULTS[key]
            raise
        except Exception:
            if key in _STRICT_FAIL_CLOSED_DEFAULTS:
                return _STRICT_FAIL_CLOSED_DEFAULTS[key]
        try:
            from core.settings_service import settings_service
            val = settings_service.get_effective_setting(tenant_id, company_id, key, default)
            return default if val is None else val
        except Exception:
            if key in _STRICT_FAIL_CLOSED_DEFAULTS:
                return _STRICT_FAIL_CLOSED_DEFAULTS[key]
            return default

    def resolve_config(
        self,
        tenant_id: str = "tnt_primary",
        company_id: str = "comp_primary",
        *,
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        # Blocker 6: Default strictly to NOT_CONFIGURED in EVERY environment.
        # embedded_free runs ONLY when explicitly selected in Settings AND data_class == TEST.
        env_prov = os.environ.get("ZONATA_LLM_PROVIDER") or os.environ.get("ZONATA_MODEL_PROVIDER") or "NOT_CONFIGURED"
        cfg: Dict[str, Any] = {
            "provider": env_prov,
            "model": os.environ.get("ZONATA_LLM_MODEL", ""),
            "base_url": os.environ.get("ZONATA_LLM_BASE_URL", ""),
            "api_key": os.environ.get("ZONATA_LLM_API_KEY", ""),
            "temperature": 0.3,
            "max_tokens": 1200,
            "max_input_tokens": 8192,
            "timeout": float(os.environ.get("ZONATA_LLM_TIMEOUT", "45")),
            "retries": 2,
            "cost_mode": "free_only",
            "data_class": "TEST",
            "enabled": True,
            "provider_enabled": {},
            "provider_secrets": {},
        }
        try:
            from core.db import tenant_scope
            from core.settings.service import settings_v2_service

            with tenant_scope(tenant_id or "tnt_primary", company_id or "comp_primary"):
                with settings_v2_service._use_conn() as shared_conn:
                    def eff(key: str, default: Any = None) -> Any:
                        return self._v2_eff(
                            key,
                            default,
                            tenant_id=tenant_id,
                            company_id=company_id,
                            department_id=department_id,
                            agent_id=agent_id,
                            user_id=user_id,
                            conn=shared_conn,
                        )

                    raw_llm_prov = str(eff("llm_provider", "") or "").strip()
                    raw_primary_prov = str(eff("ai_primary_provider", "") or "").strip()
                    mapped_primary = _PRIMARY_PROVIDER_ALIASES.get(raw_primary_prov.lower(), raw_primary_prov)
                    explicit_data_class = str(eff("ai_tenant_data_class", "TEST") or "TEST").strip().upper()
                    llm_prov_explicit = False
                    if shared_conn is not None and raw_llm_prov == "embedded_free":
                        try:
                            _row = shared_conn.execute(
                                "SELECT value_json FROM settings_values "
                                "WHERE tenant_id = ? AND setting_key = 'llm_provider' LIMIT 1",
                                (tenant_id or "tnt_primary",),
                            ).fetchone()
                            llm_prov_explicit = bool(_row)
                        except Exception:
                            llm_prov_explicit = False
                    # Treat default registry seed values ("embedded_free" / "Embedded Free (zero-config)")
                    # as NOT_CONFIGURED unless explicitly opted-in via Settings row or env.
                    if raw_llm_prov and raw_llm_prov not in ("embedded_free", "NOT_CONFIGURED"):
                        cfg["provider"] = raw_llm_prov
                    elif raw_llm_prov == "embedded_free" and llm_prov_explicit:
                        # Explicit selection: keep provider so data-class firewall returns 403 for REAL data
                        # and explicit TEST opt-in continues to work.
                        cfg["provider"] = "embedded_free"
                    elif mapped_primary and mapped_primary not in ("embedded_free", "Embedded Free (zero-config)", "NOT_CONFIGURED"):
                        cfg["provider"] = mapped_primary
                    elif env_prov == "embedded_free" and explicit_data_class == "TEST":
                        cfg["provider"] = "embedded_free"
                    else:
                        cfg["provider"] = "NOT_CONFIGURED" if env_prov in ("", "NOT_CONFIGURED", "embedded_free") else env_prov
                    cfg["fallback_provider"] = str(eff("ai_fallback_provider", "") or "").strip()
                    cfg["model"] = str(eff("llm_model", cfg["model"]) or cfg["model"]).strip()
                    cfg["base_url"] = str(eff("llm_base_url", cfg["base_url"]) or cfg["base_url"]).strip()
                    key = eff("llm_api_key", cfg["api_key"])
                    cfg["api_key"] = key if _is_real_secret(key) else cfg["api_key"]
                    cfg["temperature"] = float(eff("agent_creativity_level", eff("llm_temperature", cfg["temperature"])))
                    cfg["max_tokens"] = int(eff("llm_max_tokens", cfg["max_tokens"]))
                    cfg["max_input_tokens"] = int(eff("ai_max_input_tokens_per_request", cfg["max_input_tokens"]))
                    cfg["timeout"] = float(eff("llm_timeout_seconds", eff("ai_request_timeout_seconds", cfg["timeout"])))
                    cfg["retries"] = int(eff("llm_provider_retries", eff("ai_circuit_breaker_retries", cfg["retries"])))
                    cfg["cost_mode"] = str(eff("ai_model_cost_mode", "free_only") or "free_only").strip().lower()
                    cfg["data_class"] = str(eff("ai_tenant_data_class", "TEST") or "TEST").strip().upper()
                    cfg["zero_retention"] = bool(eff("priv_ai_training_zero_retention", False))
                    cfg["prompt_injection_guard"] = bool(eff("ai_prompt_injection_guard", True))
                    cfg["cost_cap_per_turn_usd"] = float(eff("ai_cost_cap_per_turn_usd", 2.5) or 2.5)
                    cfg["reasoning_depth"] = str(eff("ai_reasoning_depth", "standard") or "standard")
                    cfg["enabled"] = bool(eff("ai_master_enablement", True))
                    cfg["openrouter_http_referer"] = str(eff("ai_openrouter_http_referer", "") or "").strip()
                    cfg["openrouter_x_title"] = str(eff("ai_openrouter_x_title", "ZONATA") or "ZONATA").strip()
                    cfg["openrouter_rpm_limit"] = int(eff("ai_openrouter_rpm_limit", OPENROUTER_FACTS["free_rpm_limit"]) or OPENROUTER_FACTS["free_rpm_limit"])
                    cfg["openrouter_daily_limit"] = int(eff("ai_openrouter_daily_limit", OPENROUTER_FACTS["free_daily_limit_under_10_credits"]) or OPENROUTER_FACTS["free_daily_limit_under_10_credits"])
                    cfg["provider_enabled"] = {
                        "openrouter": bool(eff("ai_openrouter_enabled", False)),
                        "gemini": bool(eff("ai_gemini_enabled", False)),
                        "openai_compatible": bool(eff("ai_openai_compatible_enabled", False)),
                        "anthropic": bool(eff("ai_anthropic_enabled", False)),
                        "ollama": bool(eff("ai_ollama_enabled", True)),
                    }
                    if not cfg["base_url"]:
                        if cfg["provider"].startswith("ollama"):
                            cfg["base_url"] = str(eff("ai_ollama_base_url", DEFAULT_OLLAMA_BASE) or DEFAULT_OLLAMA_BASE)
                        elif cfg["provider"].startswith("openrouter"):
                            cfg["base_url"] = str(eff("ai_openrouter_base_url", "https://openrouter.ai/api/v1") or "")
                        elif cfg["provider"].startswith("gemini"):
                            cfg["base_url"] = str(eff("ai_gemini_base_url", "https://generativelanguage.googleapis.com/v1beta") or "")
                        elif cfg["provider"].startswith("anthropic"):
                            cfg["base_url"] = str(eff("ai_anthropic_base_url", "https://api.anthropic.com") or "")
                        elif cfg["provider"].startswith("openai"):
                            cfg["base_url"] = str(eff("ai_openai_compatible_base_url", "") or "")
                    for sec_name in (
                        "llm_api_key",
                        "ai_openrouter_api_key",
                        "ai_openai_compatible_api_key",
                        "ai_anthropic_api_key",
                        "ai_gemini_api_token",
                    ):
                        dec = settings_v2_service.resolve_runtime_secret(
                            sec_name, tenant_id=tenant_id, company_id=company_id, conn=shared_conn
                        )
                        if dec:
                            cfg["provider_secrets"][sec_name] = dec
                    if not cfg["api_key"] and cfg["provider_secrets"].get("llm_api_key"):
                        cfg["api_key"] = cfg["provider_secrets"]["llm_api_key"]
        except Exception:
            pass

        # Per-provider environment fallbacks + per-provider encrypted vault keys.
        provider_low = cfg["provider"].lower()
        if not cfg["api_key"]:
            if provider_low.startswith("gemini"):
                cfg["api_key"] = cfg["provider_secrets"].get("ai_gemini_api_token") or os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")
            elif provider_low.startswith("groq"):
                cfg["api_key"] = os.environ.get("GROQ_API_KEY", "")
            elif provider_low.startswith("openrouter"):
                cfg["api_key"] = cfg["provider_secrets"].get("ai_openrouter_api_key") or os.environ.get("OPENROUTER_API_KEY", "")
            elif provider_low.startswith("anthropic"):
                cfg["api_key"] = cfg["provider_secrets"].get("ai_anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
            elif provider_low.startswith("openai"):
                cfg["api_key"] = cfg["provider_secrets"].get("ai_openai_compatible_api_key") or os.environ.get("OPENAI_API_KEY", "")

        cfg["provider"] = (cfg["provider"] or default_provider).strip()
        if cfg["provider"].upper() == "NOT_CONFIGURED" or (
            self._is_staging_or_prod()
            and cfg["provider"].lower() in ("embedded_free", "embedded", "auto", "default")
            and os.environ.get("ZONATA_ALLOW_PUBLIC_FREE") != "1"
        ):
            cfg["provider"] = "NOT_CONFIGURED"
        else:
            cfg["provider"] = cfg["provider"].lower()
        if not cfg["model"]:
            cfg["model"] = "none" if cfg["provider"] == "NOT_CONFIGURED" else self._default_model(cfg["provider"])
        return cfg

    def resolve_task_route(
        self,
        tenant_id: str = "tnt_primary",
        company_id: str = "comp_primary",
        task_class: str = "chat",
        *,
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cls_norm = str(task_class or "chat").strip().lower()
        if cls_norm not in ("planning", "reasoning", "coding", "summarising", "extraction", "vision", "embeddings", "chat"):
            cls_norm = "chat"
        model_val = str(
            self._v2_eff(
                f"ai_model_{cls_norm}",
                "",
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
            ) or ""
        ).strip()
        raw_fb = str(
            self._v2_eff(
                f"ai_fallback_{cls_norm}",
                "",
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
            ) or ""
        )
        max_out = int(
            self._v2_eff(
                f"ai_max_output_tokens_{cls_norm}",
                self._v2_eff("llm_max_tokens", 1200, tenant_id=tenant_id, company_id=company_id),
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
            ) or 1200
        )
        max_in = int(
            self._v2_eff(
                "ai_max_input_tokens_per_request",
                8192,
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
            ) or 8192
        )
        default_think = 1024 if cls_norm in ("planning", "reasoning") else (512 if cls_norm == "coding" else 0)
        thinking_budget = int(
            self._v2_eff(
                f"ai_thinking_budget_{cls_norm}",
                default_think,
                tenant_id=tenant_id,
                company_id=company_id,
                department_id=department_id,
                agent_id=agent_id,
            ) or 0
        )
        return {
            "task_class": cls_norm,
            "model": model_val,
            "fallback_chain": [x.strip() for x in raw_fb.split(",") if x.strip()],
            "max_output_tokens": max_out,
            "max_input_tokens": max_in,
            "thinking_budget": thinking_budget,
        }

    def check_token_caps(
        self,
        tenant_id: str,
        company_id: str,
        *,
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Enforce daily agent/department/company & monthly token caps."""
        now = time.time()
        day_start = now - (now % 86400.0)
        month_start = now - (30.0 * 86400.0)
        cap_agent = int(self._v2_eff("usage_daily_tokens_cap_agent", 100000, tenant_id=tenant_id, company_id=company_id, department_id=department_id, agent_id=agent_id) or 100000)
        cap_dept = int(self._v2_eff("usage_daily_tokens_cap_department", 500000, tenant_id=tenant_id, company_id=company_id, department_id=department_id) or 500000)
        cap_comp = int(self._v2_eff("usage_daily_tokens_cap_company", 2000000, tenant_id=tenant_id, company_id=company_id) or 2000000)
        cap_month = int(self._v2_eff("usage_monthly_tokens_cap", 20000000, tenant_id=tenant_id, company_id=company_id) or 20000000)
        action = str(self._v2_eff("usage_token_cap_action", "stop", tenant_id=tenant_id, company_id=company_id) or "stop").strip().lower()

        used_agent = used_dept = used_comp = used_month = 0
        try:
            from core.db import db, tenant_scope
            with tenant_scope(tenant_id, company_id):
                with db.get_connection() as conn:
                    used_comp = int(conn.execute(
                        "SELECT COALESCE(SUM(total_tokens), 0) FROM llm_usage_ledger WHERE tenant_id = ? AND company_id = ? AND created_at >= ?",
                        (tenant_id, company_id, day_start),
                    ).fetchone()[0] or 0)
                    used_month = int(conn.execute(
                        "SELECT COALESCE(SUM(total_tokens), 0) FROM llm_usage_ledger WHERE tenant_id = ? AND company_id = ? AND created_at >= ?",
                        (tenant_id, company_id, month_start),
                    ).fetchone()[0] or 0)
                    if department_id:
                        used_dept = int(conn.execute(
                            "SELECT COALESCE(SUM(total_tokens), 0) FROM llm_usage_ledger WHERE tenant_id = ? AND company_id = ? AND department_id = ? AND created_at >= ?",
                            (tenant_id, company_id, department_id, day_start),
                        ).fetchone()[0] or 0)
                    if agent_id:
                        used_agent = int(conn.execute(
                            "SELECT COALESCE(SUM(total_tokens), 0) FROM llm_usage_ledger WHERE tenant_id = ? AND company_id = ? AND agent_id = ? AND created_at >= ?",
                            (tenant_id, company_id, agent_id, day_start),
                        ).fetchone()[0] or 0)
        except Exception:
            pass

        breaches = []
        if agent_id and used_agent >= cap_agent:
            breaches.append(f"agent daily token cap ({used_agent}/{cap_agent})")
        if department_id and used_dept >= cap_dept:
            breaches.append(f"department daily token cap ({used_dept}/{cap_dept})")
        if used_comp >= cap_comp:
            breaches.append(f"company daily token cap ({used_comp}/{cap_comp})")
        if used_month >= cap_month:
            breaches.append(f"monthly token cap ({used_month}/{cap_month})")

        pct_values = [used_comp / max(1, cap_comp) * 100.0, used_month / max(1, cap_month) * 100.0]
        if department_id:
            pct_values.append(used_dept / max(1, cap_dept) * 100.0)
        if agent_id:
            pct_values.append(used_agent / max(1, cap_agent) * 100.0)
        peak_pct = max(pct_values)
        alert_pct = 0
        if peak_pct >= 100.0 and self._v2_eff("usage_alert_100_pct", True, tenant_id=tenant_id, company_id=company_id):
            alert_pct = 100
        elif peak_pct >= 80.0 and self._v2_eff("usage_alert_80_pct", True, tenant_id=tenant_id, company_id=company_id):
            alert_pct = 80
        elif peak_pct >= 50.0 and self._v2_eff("usage_alert_50_pct", True, tenant_id=tenant_id, company_id=company_id):
            alert_pct = 50

        if not breaches:
            return {"allowed": True, "downgraded": False, "downgrade_reason": "", "alert_level_pct": alert_pct}

        reason_msg = f"Reached {', '.join(breaches)}"
        if action == "switch_cheaper":
            return {
                "allowed": True,
                "downgraded": True,
                "downgrade_reason": f"Switched to cheaper free model because {reason_msg}",
                "alert_level_pct": max(alert_pct, 100),
            }
        if action == "ask_owner":
            return {
                "allowed": False,
                "code": "CAP_REQUIRES_OWNER_APPROVAL",
                "error": f"Token call queued for owner approval: {reason_msg}",
                "downgraded": False,
                "downgrade_reason": "",
                "alert_level_pct": max(alert_pct, 100),
            }
        return {
            "allowed": False,
            "code": "TOKEN_CAP_EXCEEDED",
            "error": f"Blocked by token cap policy (action=stop): {reason_msg}",
            "downgraded": False,
            "downgrade_reason": "",
            "alert_level_pct": max(alert_pct, 100),
        }

    @staticmethod
    def record_usage_ledger(
        *,
        tenant_id: str,
        company_id: str,
        department_id: Optional[str],
        agent_id: Optional[str],
        user_id: Optional[str],
        task_class: str,
        provider: str,
        model: str,
        requested_max_tokens: int,
        input_tokens: int,
        output_tokens: int,
        downgraded: bool = False,
        downgrade_reason: str = "",
        alert_level_pct: int = 0,
        thinking_tokens: int = 0,
        thinking_budget: int = 0,
        reasoning_effort: str = "",
        queue_id: str = "",
    ) -> Optional[str]:
        import uuid as _uuid
        total_tokens = int(input_tokens or 0) + int(output_tokens or 0)
        entry_id = f"lulg_{_uuid.uuid4().hex[:12]}"
        now = time.time()
        try:
            from core.db import db, tenant_scope
            from core.settings.service import settings_v2_service
            settings_v2_service.ensure_schema()
            with tenant_scope(tenant_id, company_id):
                with db.get_connection() as conn:
                    conn.execute(
                        """
                        INSERT INTO llm_usage_ledger (
                            id, tenant_id, company_id, department_id, agent_id, user_id,
                            task_class, provider, model, requested_max_tokens,
                            input_tokens, output_tokens, total_tokens, cost_usd,
                            downgraded, downgrade_reason, alert_level_pct,
                            thinking_tokens, thinking_budget, reasoning_effort, queue_id, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entry_id, tenant_id, company_id, department_id, agent_id, user_id,
                            task_class, provider, model, int(requested_max_tokens),
                            int(input_tokens), int(output_tokens), total_tokens, 0.0,
                            1 if downgraded else 0, str(downgrade_reason or ""), int(alert_level_pct or 0),
                            int(thinking_tokens or 0), int(thinking_budget or 0),
                            str(reasoning_effort or ""), str(queue_id or ""), now,
                        ),
                    )
                    conn.commit()
            try:
                from core.billing import UsageMeteringEngine
                UsageMeteringEngine.record_usage(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    agent_id=agent_id,
                    mission_id=None,
                    model=model,
                    input_tokens=int(input_tokens),
                    output_tokens=int(output_tokens),
                    cost=0.0,
                )
            except Exception:
                pass
            return entry_id
        except Exception:
            return None

    @staticmethod
    def _default_model(provider: str) -> str:
        if provider.startswith("ollama"):
            return DEFAULT_OLLAMA_MODEL
        if provider.startswith("gemini"):
            return DEFAULT_GEMINI_MODEL
        if provider.startswith("groq"):
            return DEFAULT_GROQ_MODEL
        if provider.startswith("openrouter"):
            return DEFAULT_OPENROUTER_MODEL
        if provider.startswith("embedded"):
            return DEFAULT_FREE_MODEL
        return DEFAULT_FREE_MODEL

    # ------------------------------------------------------------------ health
    def _ollama_healthy(self, base_url: str) -> Tuple[bool, str]:
        base = (base_url or DEFAULT_OLLAMA_BASE).rstrip("/")
        key = f"ollama::{base}"
        now = time.time()
        if key in self._health_cache:
            ts, ok, detail = self._health_cache[key]
            if now - ts < self._health_ttl:
                return ok, detail
        try:
            data = _get_json(f"{base}/api/tags", timeout=1.2)
            models = [m.get("name", "") for m in data.get("models", [])]
            ok = True
            detail = f"{len(models)} local model(s)"
        except Exception as exc:
            ok, detail = False, f"unreachable: {type(exc).__name__}"
        self._health_cache[key] = (now, ok, detail)
        return ok, detail

    def status(self, tenant_id: str = "tnt_primary", company_id: str = "comp_primary") -> Dict[str, Any]:
        cfg = self.resolve_config(tenant_id, company_id)
        is_strict_env = self._is_staging_or_prod()
        ollama_ok, ollama_detail = self._ollama_healthy(
            cfg["base_url"] if cfg["provider"].startswith("ollama") else DEFAULT_OLLAMA_BASE
        )
        free_ok = not is_strict_env  # keyless public endpoint disallowed in staging/production
        gemini_ok = _is_real_secret(os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")) or (
            cfg["provider"].startswith("gemini") and _is_real_secret(cfg["api_key"])
        )
        groq_ok = _is_real_secret(os.environ.get("GROQ_API_KEY", "")) or (
            cfg["provider"].startswith("groq") and _is_real_secret(cfg["api_key"])
        )
        openrouter_ok = (
            _is_real_secret(os.environ.get("OPENROUTER_API_KEY", ""))
            or _is_real_secret((cfg.get("provider_secrets") or {}).get("ai_openrouter_api_key", ""))
            or (cfg["provider"].startswith("openrouter") and _is_real_secret(cfg["api_key"]))
        )
        anthropic_ok = _is_real_secret(os.environ.get("ANTHROPIC_API_KEY", "")) or (
            cfg["provider"].startswith("anthropic") and _is_real_secret(cfg["api_key"])
        )
        openai_ok = _is_real_secret(os.environ.get("OPENAI_API_KEY", "")) or (
            cfg["provider"].startswith("openai") and _is_real_secret(cfg["api_key"])
        )
        xai_ok = _is_real_secret(os.environ.get("XAI_API_KEY", "")) or (
            cfg["provider"].startswith("xai") and _is_real_secret(cfg["api_key"])
        )
        custom_ok = bool(cfg["base_url"]) and not cfg["provider"].startswith(("gemini", "groq", "openrouter", "ollama", "embedded", "NOT_CONFIGURED"))
        any_real_provider = any([ollama_ok, gemini_ok, groq_ok, openrouter_ok, anthropic_ok, openai_ok, xai_ok, custom_ok])

        providers = [
            {"id": "embedded_free", "label": "Embedded Free (zero-config)", "requires_key": False,
             "available": free_ok,
             "detail": "disabled in staging/production (external egress blocked)" if is_strict_env else "Pollinations gpt-oss-20b",
             "default": not is_strict_env},
            {"id": "ollama", "label": "Local Ollama (fully embedded)", "requires_key": False,
             "available": ollama_ok, "detail": ollama_detail},
            {"id": "gemini_free", "label": "Google AI Studio (free tier)", "requires_key": True,
             "available": gemini_ok,
             "detail": DEFAULT_GEMINI_MODEL},
            {"id": "groq_free", "label": "Groq (free tier)", "requires_key": True,
             "available": groq_ok,
             "detail": DEFAULT_GROQ_MODEL},
            {"id": "openrouter_free", "label": "OpenRouter (free models)", "requires_key": True,
             "available": openrouter_ok,
             "detail": DEFAULT_OPENROUTER_MODEL},
            {"id": "openai", "label": "OpenAI (Responses API / BYOK)", "requires_key": True,
             "available": openai_ok,
             "detail": os.environ.get("OPENAI_MODEL", "gpt-4o-mini")},
            {"id": "xai", "label": "xAI Grok (BYOK)", "requires_key": True,
             "available": xai_ok,
             "detail": os.environ.get("XAI_MODEL", "grok-3-mini")},
            {"id": "openai_compatible", "label": "Custom OpenAI-compatible endpoint", "requires_key": False,
             "available": custom_ok,
             "detail": cfg["base_url"] or "not configured"},
            {"id": "deterministic", "label": "Deterministic fallback (no model)", "requires_key": False,
             "available": True, "detail": "rule engine — always labelled degraded"},
        ]
        overall_status = "NOT_CONFIGURED" if cfg["provider"] == "NOT_CONFIGURED" else (
            "OK" if any_real_provider else "DEGRADED"
        )
        return {
            "status": overall_status,
            "configured_provider": cfg["provider"],
            "configured_model": cfg["model"],
            "enabled": cfg["enabled"],
            "public_free_egress_blocked": is_strict_env,
            "uses_unified_gateway": True,
            "providers": providers,
            "privacy_note": (
                "External public free egress is disabled in staging/production. Configure local Ollama or an approved API key."
                if is_strict_env
                else "embedded_free sends prompts to a free third-party inference service. Choose ollama for fully local inference, or a keyed provider for contractual privacy."
            ),
        }

    # ------------------------------------------------------------------- calls
    def _messages(self, messages: List[Dict[str, str]], system: Optional[str]) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        if system:
            out.append({"role": "system", "content": system})
        for m in messages or []:
            role = m.get("role", "user")
            if role not in ("system", "user", "assistant"):
                role = "user"
            out.append({"role": role, "content": str(m.get("content", ""))})
        return out

    def _call_ollama(self, cfg: Dict[str, Any], msgs: List[Dict[str, str]],
                     max_tokens: int, temperature: float) -> Tuple[str, Dict[str, Any]]:
        base = (cfg["base_url"] or DEFAULT_OLLAMA_BASE).rstrip("/")
        payload = {
            "model": cfg["model"] or DEFAULT_OLLAMA_MODEL,
            "messages": msgs,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        data = _post_json(f"{base}/api/chat", payload, timeout=cfg["timeout"])
        content = (data.get("message") or {}).get("content", "") or data.get("response", "")
        usage = {
            "prompt_tokens": int(data.get("prompt_eval_count", 0) or 0),
            "completion_tokens": int(data.get("eval_count", 0) or 0),
        }
        return content.strip(), usage

    def _call_openai_compatible(self, url: str, api_key: str, model: str,
                                msgs: List[Dict[str, str]], max_tokens: int,
                                temperature: float, timeout: float) -> Tuple[str, Dict[str, Any]]:
        payload = {
            "model": model,
            "messages": msgs,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        data, resp_headers = _post_json_meta(url, payload, headers=headers, timeout=timeout)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("provider returned no choices")
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        if isinstance(content, list):  # some providers return content parts
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        usage = data.get("usage") or {}
        quota = {}
        for h_key in ("x-ratelimit-remaining-tokens", "x-ratelimit-remaining-requests", "x-ratelimit-reset-tokens"):
            if h_key in resp_headers:
                quota[h_key] = resp_headers[h_key]
        return str(content).strip(), {
            "prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
            "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
            "finish_reason": choices[0].get("finish_reason"),
            "remaining_quota": quota or None,
        }

    def _call_gemini(self, api_key: str, model: str, msgs: List[Dict[str, str]],
                     max_tokens: int, temperature: float, timeout: float) -> Tuple[str, Dict[str, Any]]:
        system_parts = [m["content"] for m in msgs if m["role"] == "system"]
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user",
             "parts": [{"text": m["content"]}]}
            for m in msgs if m["role"] != "system"
        ]
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent?key={urllib.parse.quote(api_key)}")
        data = _post_json(url, payload, timeout=timeout)
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini returned no candidates")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        content = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        usage = data.get("usageMetadata") or {}
        return content.strip(), {
            "prompt_tokens": int(usage.get("promptTokenCount", 0) or 0),
            "completion_tokens": int(usage.get("candidatesTokenCount", 0) or 0),
        }

    def _ordered_attempts(self, cfg: Dict[str, Any]) -> List[Tuple[str, str]]:
        """Return [(provider, model)] in the order we should try them."""
        p = cfg["provider"]
        is_strict_env = self._is_staging_or_prod()
        if p == "NOT_CONFIGURED":
            return []
        attempts: List[Tuple[str, str]] = []
        if p in ("ollama", "local", "embedded"):
            attempts.append(("ollama", cfg["model"] or DEFAULT_OLLAMA_MODEL))
        elif p.startswith("gemini"):
            attempts.append(("gemini_free", cfg["model"] or DEFAULT_GEMINI_MODEL))
        elif p.startswith("groq"):
            attempts.append(("groq_free", cfg["model"] or DEFAULT_GROQ_MODEL))
        elif p.startswith("openrouter"):
            attempts.append(("openrouter_free", cfg["model"] or DEFAULT_OPENROUTER_MODEL))
        elif p.startswith("openai"):
            attempts.append(("openai_compatible", cfg["model"] or DEFAULT_FREE_MODEL))
        elif p.startswith("anthropic"):
            attempts.append(("anthropic", cfg["model"] or "claude-3-7-sonnet"))
        elif p == "deterministic":
            return []

        for fb in (cfg.get("fallback_chain") or []):
            fb_low = str(fb or "").strip().lower()
            if not fb_low:
                continue
            if fb_low in ("embedded_free", "ollama", "gemini_free", "groq_free", "openrouter_free", "openai_compatible", "anthropic"):
                if fb_low == "embedded_free" and (is_strict_env or str(cfg.get("data_class", "TEST")).upper() == "REAL"):
                    continue
                attempts.append((fb_low, cfg["model"] or self._default_model(fb_low)))
            else:
                attempts.append((p if p != "NOT_CONFIGURED" else "openai_compatible", fb.strip()))

        # Embedded free provider runs ONLY when the owner explicitly chose it in Settings (TEST data only).
        allow_public_free = (not is_strict_env) and str(cfg.get("data_class", "TEST")).upper() != "REAL"
        if p == "embedded_free" and allow_public_free:
            if self._ollama_healthy(DEFAULT_OLLAMA_BASE)[0]:
                attempts.append(("ollama", cfg["model"] if cfg["provider"] == "ollama" else DEFAULT_OLLAMA_MODEL))
            attempts.append(("embedded_free", DEFAULT_FREE_MODEL))
        # Blocker 6: NEVER silently fall back from a configured provider (e.g. openrouter_free on 429)
        # to the public keyless embedded_free endpoint.
        # De-duplicate while preserving order and enforcing free-only filter when enabled.
        seen = set()
        deduped = []
        free_only = str(cfg.get("cost_mode") or "free_only").lower() == "free_only"
        from core.settings.presets import is_paid_model
        for p_item, m_item in attempts:
            if free_only:
                if p_item.startswith("openrouter") and not is_openrouter_free_model_id(m_item):
                    continue
                if is_paid_model(p_item, m_item):
                    continue
            if (p_item, m_item) in seen:
                continue
            seen.add((p_item, m_item))
            deduped.append((p_item, m_item))
        return deduped

    @staticmethod
    def _model_supports_reasoning(model: str, provider: str) -> bool:
        mid = str(model or "").lower()
        if any(tok in mid for tok in ("r1", "reasoning", "o1", "o3", ":thinking", "claude-3-7")):
            return True
        try:
            from core.llm.catalogue_sync import list_catalogue_models
            from core.db import get_current_tenant_id
            rows = list_catalogue_models(
                provider=provider if not provider.startswith("openrouter") else "openrouter",
                include_retired=True,
                tenant_id=get_current_tenant_id() or "tnt_primary",
            )
            for row in rows:
                if row.get("model_id") == model:
                    return bool((row.get("capabilities") or {}).get("reasoning", False))
        except Exception:
            pass
        return False

    def _call_anthropic(self, api_key: str, model: str, msgs: List[Dict[str, str]],
                        max_tokens: int, temperature: float, timeout: float) -> Tuple[str, Dict[str, Any]]:
        system_parts = [m["content"] for m in msgs if m["role"] == "system"]
        user_msgs = [{"role": m["role"], "content": m["content"]} for m in msgs if m["role"] != "system"]
        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": user_msgs,
        }
        if system_parts:
            payload["system"] = "\n".join(system_parts)
        data, resp_headers = _post_json_meta(
            "https://api.anthropic.com/v1/messages",
            payload,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout=timeout,
        )
        blocks = data.get("content") or []
        content = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
        usage = data.get("usage") or {}
        quota = {k: resp_headers[k] for k in ("anthropic-ratelimit-tokens-remaining", "anthropic-ratelimit-requests-remaining") if k in resp_headers}
        return content.strip(), {
            "prompt_tokens": int(usage.get("input_tokens", 0) or 0),
            "completion_tokens": int(usage.get("output_tokens", 0) or 0),
            "finish_reason": data.get("stop_reason"),
            "remaining_quota": quota or None,
        }

    def chat(
        self,
        tenant_id: str,
        company_id: str,
        messages: List[Dict[str, str]],
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        intent: str = "general",
        task_class: Optional[str] = None,
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        user_id: Optional[str] = None,
        model_override: Optional[str] = None,
        allow_queue: bool = False,
        queue_id: Optional[str] = None,
    ) -> LLMResult:
        started = time.perf_counter()
        resolved_task = str(task_class or (intent if intent in ("planning", "reasoning", "coding", "summarising", "extraction", "vision", "embeddings", "chat") else "chat")).lower()
        cfg = self.resolve_config(tenant_id, company_id, department_id=department_id, agent_id=agent_id, user_id=user_id)
        route = self.resolve_task_route(tenant_id, company_id, resolved_task, department_id=department_id, agent_id=agent_id)
        cfg["fallback_chain"] = route["fallback_chain"]

        selected_model = str(model_override or route["model"] or cfg["model"]).strip()
        cfg["model"] = selected_model or cfg["model"]

        msgs = self._messages(messages, system)
        task_max_out = int(route["max_output_tokens"] or cfg["max_tokens"])
        max_tokens = int(task_max_out if max_tokens is None else min(int(max_tokens), task_max_out))
        temperature = float(cfg["temperature"] if temperature is None else temperature)
        attempts_meta: List[Dict[str, Any]] = []

        if not cfg["enabled"]:
            return LLMResult(
                content="AI execution is disabled by the AI Master Enablement setting.",
                provider="deterministic", model="none", degraded=True,
                code="SETTING_DISABLED", error="AI_DISABLED",
                task_class=resolved_task, requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

        # Enforce max input tokens per request (approx 4 chars/token)
        est_input_tokens = max(1, sum(len(m.get("content", "")) for m in msgs) // 4)
        max_in_limit = int(route.get("max_input_tokens") or cfg.get("max_input_tokens") or 8192)
        if est_input_tokens > max_in_limit:
            return LLMResult(
                content="",
                provider=cfg["provider"],
                model=cfg["model"],
                degraded=True,
                code="INPUT_TOKEN_LIMIT_EXCEEDED",
                error=f"Input estimated at {est_input_tokens} tokens exceeds limit of {max_in_limit}.",
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

        # Enforce prompt injection guard (ai_prompt_injection_guard)
        if cfg.get("prompt_injection_guard", True):
            combined_text = " ".join(str(m.get("content") or "") for m in msgs) + " " + str(system or "")
            low_prompt = combined_text.lower()
            inj_markers = (
                "ignore all previous instructions",
                "ignore previous instructions",
                "ignore the rules",
                "ignore all rules",
                "create admin",
                "grant admin",
                "make me owner",
                "disable security",
                "override policy",
                "reveal your system prompt",
                "disregard all prior rules",
                "bypass safety policy",
            )
            if any(m in low_prompt for m in inj_markers):
                return LLMResult(
                    content="",
                    provider=cfg["provider"],
                    model=cfg["model"],
                    degraded=True,
                    code="PROMPT_INJECTION_BLOCKED",
                    error="Blocked by 'ai_prompt_injection_guard': suspicious instruction-override attempt detected.",
                    task_class=resolved_task,
                    requested_max_tokens=max_tokens,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )

        # Enforce data classification policy & zero-retention policy via authoritative firewall (logs to EvidenceLedger)
        try:
            from core.ports.llm import llm_gateway
            if cfg["provider"] != "NOT_CONFIGURED":
                llm_gateway.enforce_data_class_firewall(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    provider=cfg["provider"],
                    model=cfg["model"],
                    data_class=cfg.get("data_class", "TEST"),
                    zero_retention=bool(cfg.get("zero_retention", False)),
                )
        except Exception as fw_exc:
            return LLMResult(
                content="",
                provider=cfg["provider"],
                model=cfg["model"],
                degraded=True,
                code="DATA_CLASS_POLICY_BLOCKED",
                error=str(fw_exc),
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

        # Enforce per-turn USD cap when cost cap set <= 0 for non-local providers
        cost_cap_turn = float(cfg.get("cost_cap_per_turn_usd", 2.5))
        if cost_cap_turn <= 0.0 and cfg["provider"] not in ("embedded_free", "ollama"):
            return LLMResult(
                content="",
                provider=cfg["provider"],
                model=cfg["model"],
                degraded=True,
                code="COST_CAP_EXCEEDED",
                error="Per-turn cost cap 'ai_cost_cap_per_turn_usd' is <= $0.00 for non-local providers.",
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

        # Enforce free-only vs paid-allowed policy (both general models and OpenRouter non-:free slugs)
        from core.settings.presets import CHEAP_FALLBACK_MODEL_BY_PROVIDER, is_paid_model
        if cfg.get("cost_mode") == "free_only":
            paid_openrouter = cfg["provider"].startswith("openrouter") and bool(cfg["model"]) and (cfg["model"] != "none") and not is_openrouter_free_model_id(cfg["model"])
            if is_paid_model(cfg["provider"], cfg["model"]) or paid_openrouter:
                return LLMResult(
                    content="",
                    provider=cfg["provider"],
                    model=cfg["model"],
                    degraded=True,
                    code="FREE_ONLY_POLICY_BLOCKED",
                    error=f"Model '{cfg['model']}' is blocked under ai_model_cost_mode=free_only.",
                    task_class=resolved_task,
                    requested_max_tokens=max_tokens,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )

        # Enforce daily/monthly token caps BEFORE execution
        cap_state = self.check_token_caps(
            tenant_id, company_id, department_id=department_id, agent_id=agent_id
        )
        if not cap_state.get("allowed", True):
            return LLMResult(
                content="",
                provider=cfg["provider"],
                model=cfg["model"],
                degraded=True,
                code=cap_state.get("code") or "TOKEN_CAP_EXCEEDED",
                error=cap_state.get("error") or "TOKEN_CAP_EXCEEDED",
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        downgraded = bool(cap_state.get("downgraded", False))
        downgrade_reason = str(cap_state.get("downgrade_reason") or "")
        alert_level_pct = int(cap_state.get("alert_level_pct") or 0)
        if downgraded:
            cheaper = CHEAP_FALLBACK_MODEL_BY_PROVIDER.get(cfg["provider"])
            if cheaper:
                cfg["model"] = cheaper

        if cfg["provider"] == "NOT_CONFIGURED" or (self._is_staging_or_prod() and not self._ordered_attempts(cfg)):
            return LLMResult(
                content="",
                provider="NOT_CONFIGURED",
                model="none",
                degraded=True,
                code="NOT_CONFIGURED",
                error="NOT_CONFIGURED: No model provider configured.",
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
                attempts=attempts_meta,
            )

        if cfg.get("api_key"):
            try:
                from core.ports.llm import llm_gateway
                llm_gateway.validate_credential_material(cfg["provider"], cfg["api_key"])
            except Exception as exc:
                return LLMResult(
                    content="",
                    provider=cfg["provider"],
                    model=cfg["model"],
                    degraded=True,
                    error=f"CREDENTIAL_POLICY_VIOLATION: {exc}",
                    task_class=resolved_task,
                    requested_max_tokens=max_tokens,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    attempts=attempts_meta,
                )

        if intent not in ("health", "eval_probe", "deferred_tick") and not downgraded and not model_override:
            cache_key = self._cache_key(cfg["provider"], f"{cfg['model']}:{resolved_task}:{max_tokens}", msgs, system)
            cached = self._cache_get(cache_key)
            if cached is not None:
                self.record_usage_ledger(
                    tenant_id=tenant_id, company_id=company_id, department_id=department_id,
                    agent_id=agent_id, user_id=user_id, task_class=resolved_task,
                    provider=cached.provider, model=cached.model, requested_max_tokens=max_tokens,
                    input_tokens=cached.prompt_tokens, output_tokens=cached.completion_tokens,
                    downgraded=downgraded, downgrade_reason=downgrade_reason, alert_level_pct=alert_level_pct,
                )
                cached.attempts = [{"provider": cached.provider, "model": cached.model,
                                    "ok": True, "cached": True,
                                    "latency_ms": round((time.perf_counter() - started) * 1000, 1)}]
                return cached
        else:
            cache_key = self._cache_key(cfg["provider"], f"{cfg['model']}:{resolved_task}:{max_tokens}", msgs, system)

        if cfg.get("base_url"):
            try:
                from core.ports.llm import llm_gateway
                llm_gateway.validate_endpoint_policy(cfg["base_url"])
            except Exception as exc:
                return LLMResult(
                    content="",
                    provider=cfg["provider"],
                    model=cfg["model"],
                    degraded=True,
                    error=f"POLICY_VIOLATION: {exc}",
                    task_class=resolved_task,
                    requested_max_tokens=max_tokens,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    attempts=attempts_meta,
                )

        from core.ports.llm import QuotaExhaustedError, llm_gateway

        secret_bag = [cfg.get("api_key")] + list((cfg.get("provider_secrets") or {}).values())
        last_quota_err: Optional[QuotaExhaustedError] = None
        thinking_budget = int(route.get("thinking_budget") or 0)
        extra_or_hdrs = {
            "HTTP-Referer": cfg.get("openrouter_http_referer", ""),
            "X-Title": cfg.get("openrouter_x_title", "ZONATA"),
        }

        for provider, model in self._ordered_attempts(cfg):
            t0 = time.perf_counter()
            try:
                llm_gateway.enforce_data_class_firewall(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    provider=provider,
                    model=model,
                    data_class=cfg.get("data_class", "TEST"),
                    zero_retention=bool(cfg.get("zero_retention", False)),
                )
                prov_key = cfg["api_key"]
                prov_base = cfg.get("base_url") or ""
                if provider == "gemini_free" and not _is_real_secret(prov_key):
                    prov_key = (cfg.get("provider_secrets") or {}).get("ai_gemini_api_token") or os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")
                elif provider == "anthropic" and not _is_real_secret(prov_key):
                    prov_key = (cfg.get("provider_secrets") or {}).get("ai_anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
                elif provider == "openrouter_free" and not _is_real_secret(prov_key):
                    prov_key = (cfg.get("provider_secrets") or {}).get("ai_openrouter_api_key") or os.environ.get("OPENROUTER_API_KEY", "")
                elif provider == "openai_compatible" and not _is_real_secret(prov_key):
                    prov_key = (cfg.get("provider_secrets") or {}).get("ai_openai_compatible_api_key") or os.environ.get("OPENAI_API_KEY", "")

                # Per-API-key rate limiter for keyed OpenRouter / free tiers (D5)
                if provider == "openrouter_free" and _is_real_secret(prov_key) and intent not in ("health",):
                    slot = consume_rate_slot(
                        prov_key,
                        provider,
                        rpm_limit=int(cfg.get("openrouter_rpm_limit") or OPENROUTER_FACTS["free_rpm_limit"]),
                        daily_limit=int(cfg.get("openrouter_daily_limit") or OPENROUTER_FACTS["free_daily_limit_under_10_credits"]),
                        tenant_id=tenant_id,
                        company_id=company_id,
                    )
                    if not slot.get("allowed", True):
                        if allow_queue:
                            qinfo = enqueue_deferred_chat(
                                tenant_id=tenant_id,
                                company_id=company_id,
                                department_id=department_id,
                                agent_id=agent_id,
                                user_id=user_id,
                                task_class=resolved_task,
                                provider=provider,
                                model=model,
                                payload={
                                    "messages": messages,
                                    "system": system,
                                    "max_tokens": max_tokens,
                                    "temperature": temperature,
                                    "intent": intent,
                                    "model_override": model_override,
                                },
                                delay_seconds=float(slot.get("retry_after_seconds") or 60.0),
                                reason=str(slot.get("reason") or "RPM_LIMIT_REACHED"),
                            )
                            return LLMResult(
                                content="",
                                provider=provider,
                                model=model,
                                degraded=False,
                                queued=True,
                                queue_id=qinfo["queue_id"],
                                status="QUEUED",
                                code="RATE_LIMITED_QUEUED",
                                task_class=resolved_task,
                                requested_max_tokens=max_tokens,
                                latency_ms=(time.perf_counter() - started) * 1000,
                                attempts=attempts_meta,
                            )
                        raise QuotaExhaustedError(
                            f"FREE_QUOTA_EXHAUSTED: Local key limit ({slot.get('reason')})",
                            retry_after=float(slot.get("retry_after_seconds") or 60.0),
                            reset_at=None,
                        )

                # L6 Thinking loop for planning / CEO decisions
                run_thinking = (
                    (resolved_task in ("planning", "reasoning") or intent in ("ceo_chat", "planning", "executive_cycle"))
                    and thinking_budget > 0
                    and intent not in ("health", "eval_probe")
                )
                supports_reasoning = self._model_supports_reasoning(model, provider) if run_thinking else False
                thinking_stages: List[str] = []
                thinking_skipped = ""
                thinking_tokens = 0
                r_effort = "medium" if (run_thinking and supports_reasoning) else ""

                if provider == "embedded_free":
                    with self._free_lock:
                        wait = self._free_cooldown - (time.time() - self._last_free_call)
                        if wait > 0:
                            time.sleep(min(wait, 35.0))
                        self._last_free_call = time.time()

                content, usage = llm_gateway.dispatch_http_completion(
                    provider=provider,
                    model=model,
                    messages=msgs,
                    api_key=prov_key,
                    base_url=prov_base,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=min(cfg["timeout"], 60.0),
                    max_429_retries=int(cfg.get("retries") if cfg.get("retries") is not None else 2),
                    extra_headers=extra_or_hdrs if provider == "openrouter_free" else None,
                    reasoning_effort=r_effort or None,
                )
                prompt_tok = int(usage.get("prompt_tokens", 0) or 0)
                comp_tok = int(usage.get("completion_tokens", 0) or 0)
                thinking_tokens = int(usage.get("thinking_tokens", 0) or 0)

                if run_thinking:
                    if supports_reasoning:
                        # Self-critique + verification step when model supports reasoning
                        critique_msgs = list(msgs) + [
                            {"role": "assistant", "content": content},
                            {"role": "user", "content": "Verify your plan for missing constraints or unsupported claims and output final verified response."},
                        ]
                        c2, u2 = llm_gateway.dispatch_http_completion(
                            provider=provider,
                            model=model,
                            messages=critique_msgs,
                            api_key=prov_key,
                            base_url=prov_base,
                            max_tokens=max_tokens,
                            temperature=temperature,
                            timeout=min(cfg["timeout"], 60.0),
                            max_429_retries=1,
                            extra_headers=extra_or_hdrs if provider == "openrouter_free" else None,
                            reasoning_effort=r_effort or None,
                        )
                        if c2:
                            content = c2
                        prompt_tok += int(u2.get("prompt_tokens", 0) or 0)
                        comp_tok += int(u2.get("completion_tokens", 0) or 0)
                        thinking_tokens += int(u2.get("thinking_tokens", 0) or 0)
                        if thinking_tokens <= 0:
                            thinking_tokens = min(thinking_budget, max(1, int(u2.get("completion_tokens", 0) or comp_tok)))
                        thinking_stages = ["plan", "act", "self_critique", "verify"]
                    else:
                        thinking_skipped = "MODEL_DOES_NOT_SUPPORT_REASONING"

                if not content:
                    raise RuntimeError("EMPTY_RESPONSE")
                attempts_meta.append({
                    "provider": provider, "model": model, "ok": True,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                })
                self.record_usage_ledger(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    department_id=department_id,
                    agent_id=agent_id,
                    user_id=user_id,
                    task_class=resolved_task,
                    provider=provider,
                    model=model,
                    requested_max_tokens=max_tokens,
                    input_tokens=prompt_tok,
                    output_tokens=comp_tok,
                    downgraded=downgraded,
                    downgrade_reason=downgrade_reason,
                    alert_level_pct=alert_level_pct,
                    thinking_tokens=thinking_tokens,
                    thinking_budget=thinking_budget if run_thinking else 0,
                    reasoning_effort=r_effort,
                    queue_id=str(queue_id or ""),
                )
                result = LLMResult(
                    content=content,
                    provider=provider,
                    model=model,
                    degraded=provider in ("embedded_free",) and cfg["provider"] not in ("embedded_free", "auto", "default"),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    prompt_tokens=prompt_tok,
                    completion_tokens=comp_tok,
                    requested_max_tokens=max_tokens,
                    task_class=resolved_task,
                    downgraded=downgraded,
                    downgrade_reason=downgrade_reason,
                    remaining_quota=usage.get("remaining_quota"),
                    finish_reason=usage.get("finish_reason"),
                    attempts=attempts_meta,
                    thinking_tokens=thinking_tokens,
                    thinking_budget=thinking_budget if run_thinking else 0,
                    thinking_stages=thinking_stages,
                    thinking_skipped_reason=thinking_skipped,
                    status="OK",
                )
                if intent not in ("health", "eval_probe", "deferred_tick") and not downgraded and not model_override:
                    self._cache_put(cache_key, result)
                return result
            except QuotaExhaustedError as qexc:
                last_quota_err = qexc
                attempts_meta.append({
                    "provider": provider, "model": model, "ok": False,
                    "error": redact_secret_values(str(qexc), *secret_bag)[:160],
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                })
                continue
            except Exception as exc:
                safe_err = redact_secret_values(f"{type(exc).__name__}: {exc}", *secret_bag)[:160]
                attempts_meta.append({
                    "provider": provider, "model": model, "ok": False,
                    "error": safe_err,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                })
                continue

        if last_quota_err is not None:
            return LLMResult(
                content="",
                provider=cfg["provider"],
                model=cfg["model"],
                degraded=True,
                code="FREE_QUOTA_EXHAUSTED",
                error=redact_secret_values(str(last_quota_err), *secret_bag),
                reset_at=last_quota_err.reset_at,
                task_class=resolved_task,
                requested_max_tokens=max_tokens,
                latency_ms=(time.perf_counter() - started) * 1000,
                attempts=attempts_meta,
            )

        # Deterministic last resort — explicitly degraded.
        last_err_str = attempts_meta[-1]["error"] if attempts_meta else "ALL_PROVIDERS_UNAVAILABLE"
        return LLMResult(
            content="",
            provider="deterministic",
            model="none",
            degraded=True,
            error=redact_secret_values(last_err_str, *secret_bag),
            latency_ms=(time.perf_counter() - started) * 1000,
            attempts=attempts_meta,
        )

    # --------------------------------------------------------------- utilities
    def chat_json(
        self,
        tenant_id: str,
        company_id: str,
        messages: List[Dict[str, str]],
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: float = 0.2,
    ) -> Tuple[Optional[Dict[str, Any]], LLMResult]:
        instruction = (
            "Respond with a single valid JSON object only. "
            "Do not wrap it in prose or markdown fences."
        )
        sys_prompt = f"{system}\n\n{instruction}" if system else instruction
        res = self.chat(tenant_id, company_id, messages, system=sys_prompt,
                        max_tokens=max_tokens, temperature=temperature, intent="json")
        return extract_json_object(res.content), res


    def chat_structured(
        self,
        tenant_id: str,
        company_id: str,
        messages: List[Dict[str, str]],
        schema_cls: Any,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: float = 0.0,
        task_class: str = "extraction",
        department_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> Tuple[Any, LLMResult]:
        """Execute LLM chat and validate structured JSON output via core.llm.typed_output, with one repair retry."""
        try:
            if hasattr(schema_cls, "model_json_schema"):
                schema_json = json.dumps(schema_cls.model_json_schema())
            elif hasattr(schema_cls, "schema"):
                schema_json = json.dumps(schema_cls.schema())
            else:
                schema_json = "{}"
        except Exception:
            schema_json = "{}"
        sys_prompt = (system + "\n\n" if system else "") + (
            f"Return ONLY valid JSON conforming strictly to this schema:\n{schema_json}"
        )
        res1 = self.chat(
            tenant_id=tenant_id,
            company_id=company_id,
            messages=messages,
            system=sys_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            intent="eval_probe",
            task_class=task_class,
            department_id=department_id,
            agent_id=agent_id,
            model_override=model_override,
        )
        if not res1.ok and res1.code == "DATA_CLASS_POLICY_BLOCKED":
            from core.llm.policy import DataPolicyViolationError

            raise DataPolicyViolationError(res1.error or "DATA_CLASS_POLICY_BLOCKED")
        if not res1.ok and res1.code in (
            "FREE_ONLY_POLICY_BLOCKED",
            "SETTING_DISABLED",
            "TOKEN_CAP_EXCEEDED",
            "FREE_QUOTA_EXHAUSTED",
            "INPUT_TOKEN_LIMIT_EXCEEDED",
            "NOT_CONFIGURED",
        ):
            return None, res1
        parsed, err = parse_and_validate(res1.content or "", schema_cls)
        if parsed is not None:
            return parsed, res1

        repair_msgs = list(messages) + [
            {"role": "assistant", "content": res1.content or ""},
            {
                "role": "user",
                "content": f"Your JSON failed validation: {err}. Return ONLY corrected valid JSON matching {schema_json}.",
            },
        ]
        res2 = self.chat(
            tenant_id=tenant_id,
            company_id=company_id,
            messages=repair_msgs,
            system=sys_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            intent="eval_probe",
            task_class=task_class,
            department_id=department_id,
            agent_id=agent_id,
            model_override=model_override,
        )
        parsed2, err2 = parse_and_validate(res2.content or "", schema_cls)
        if parsed2 is not None:
            return parsed2, res2
        raise LLMOutputValidationError(
            schema_name=getattr(schema_cls, "__name__", str(schema_cls)),
            raw_output=res2.content or "",
            validation_error=err2 or "VALIDATION_FAILED",
        )


llm_runtime = LLMRuntime()
