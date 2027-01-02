"""
ZONATA Sovereign Core — LLMGateway Port & Multi-Tier Sovereign Adapters
Implements OpenCode Step 2B: Tiers, budgets, schemas, circuit breakers, and honest tracing.
"""

import os
import time
import json
import uuid
import random
import hashlib
import logging
import urllib.request
import urllib.error

logger = logging.getLogger("zonata.ports.llm")
from typing import Dict, Any, Optional, List, Tuple, Type, TypeVar
from dataclasses import dataclass
from enum import Enum
from pydantic import BaseModel

from core.db import db, tenant_scoped, tenant_scope
from core.ports.base import (
    Port,
    PortStatus,
    ProviderResult,
    NotConfiguredProvider,
    SandboxProvider,
    port_registry,
)
from core.llm.budget import llm_budget_manager, BudgetExhaustionError
from core.llm.policy import tenant_model_policy, DataPolicyViolationError
from core.llm.prompts import prompt_registry, wrap_untrusted_content
from core.llm.typed_output import parse_and_validate, LLMOutputValidationError
from core.llm.openrouter_facts import OPENROUTER_FACTS, PROVIDER_CONFIDENTIALITY_DEFAULTS
from core.llm.rate_limit import redact_secret_values

RETIRED_ROUTERS: Tuple[str, ...] = (
    "core.model_gateway",
    "core.model_gateway_v4",
    "core.model_router_v6",
    "core.cognitive_model_router",
)


class ModelSecurityException(PermissionError):
    """Raised when prompt or model dispatch violates DLP/firewall policy."""


class QuotaExhaustedError(RuntimeError):
    """Raised when upstream returns 429 or free-tier quota is exhausted."""

    def __init__(self, message: str, *, retry_after: Optional[float] = None, reset_at: Optional[float] = None):
        super().__init__(message)
        self.code = "FREE_QUOTA_EXHAUSTED"
        self.retry_after = retry_after
        self.reset_at = reset_at  # Never invented; None unless upstream explicitly provides one.

T = TypeVar("T", bound=BaseModel)


class ModelTier(str, Enum):
    PLANNER = "PLANNER"
    WORKER = "WORKER"
    FAST = "FAST"
    VISION = "VISION"
    EMBEDDING = "EMBEDDING"


@dataclass
class LLMGenerationResult:
    status: PortStatus
    provider: str
    model: str
    tier: ModelTier
    text: str
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int
    latency_ms: float
    trace_id: str
    sandbox: bool
    fallback_used: bool = False
    error: Optional[str] = None


class CircuitBreaker:
    """Per-provider circuit breaker guarding against cascading outages."""
    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN

    def record_success(self):
        self.failure_count = 0
        self.state = "CLOSED"

    def record_failure(self):
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"

    def is_available(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            if time.time() - self.last_failure_time > self.reset_timeout:
                self.state = "HALF_OPEN"
                return True
            return False
        return True  # HALF_OPEN allows probe


# Default price catalog (integer micro-USD per 1,000 tokens; dynamically augmented via discover_models)
# 1 USD = 1,000,000 micro-USD.
# Price 0 ONLY when a provider is explicitly configured as free tier (see ZONATA_FREE_TIER_PROVIDERS).
# Any unknown model defaults to the conservative rate (3000, 15000) micro-USD / 1k tokens.
PRICE_CATALOG_MICRO_USD: Dict[str, Tuple[int, int]] = {
    "sandbox-stub": (1500, 6000),
}

# Current provider family hints ordered dynamically (confirmed via /v1/models discovery API)
DEFAULT_TIER_PROVIDER_CHAIN: Dict[ModelTier, List[Tuple[str, str]]] = {
    ModelTier.PLANNER: [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")],
    ModelTier.WORKER: [("anthropic", "claude-sonnet-5-5"), ("openai", "gpt-5-mini")],
    ModelTier.FAST: [("anthropic", "claude-haiku-5-5"), ("google", "gemini-3.5-flash-lite")],
    ModelTier.VISION: [("google", "gemini-3.5-flash-lite"), ("anthropic", "claude-sonnet-5-5")],
    ModelTier.EMBEDDING: [("openai", "text-embedding-3-small"), ("google", "gemini-3.5-flash-lite")],
}

TASK_EVAL_THRESHOLDS: Dict[str, Dict[str, float]] = {
    "coding": {"reasoning": 0.85, "tool_call_accuracy": 0.88, "coding": 0.85, "policy_compliance": 0.99, "max_hallucination_rate": 0.05},
    "research": {"reasoning": 0.82, "research": 0.85, "policy_compliance": 0.99, "max_hallucination_rate": 0.04},
    "tool_use": {"tool_call_accuracy": 0.92, "policy_compliance": 0.99, "max_hallucination_rate": 0.05},
    "default": {"reasoning": 0.80, "tool_call_accuracy": 0.85, "policy_compliance": 0.99, "max_hallucination_rate": 0.05},
}

_CONSUMER_CREDENTIAL_MARKERS = ("sk-ant-sid", "sessionkey=", "__secure-next-auth.session-token")
_CONSUMER_WEB_HOSTS = ("claude.ai", "chatgpt.com", "chat.openai.com", "grok.com", "gemini.google.com")


class LLMGatewayPort(Port):
    """Sovereign Multi-Tier LLM Gateway Port."""

    SUPPORTED_PROVIDERS = (
        "anthropic",
        "openai",
        "google",
        "xai",
        "openrouter",
        "openai_compatible",
        "ollama",
        "vllm",
        "llamacpp",
        "sandbox",
    )

    def __init__(self):
        super().__init__("llm")
        self._circuit_breakers: Dict[str, CircuitBreaker] = {}
        self._model_registry: Dict[str, Dict[str, Any]] = {}
        self._ensure_tables()

    def _ensure_tables(self):
        try:
            with db.get_connection() as conn:
                if not db.pg_tables_ready(conn, "model_calls"):
                    cur = conn.cursor()
                    cur.execute("""
                    CREATE TABLE IF NOT EXISTS model_calls (
                        call_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        company_id TEXT NOT NULL,
                        trace_id TEXT NOT NULL,
                        correlation_id TEXT,
                        tier TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        model TEXT NOT NULL,
                        prompt_id TEXT NOT NULL,
                        prompt_hash TEXT NOT NULL,
                        input_tokens INTEGER NOT NULL,
                        output_tokens INTEGER NOT NULL,
                        cost_micro_usd INTEGER NOT NULL,
                        currency TEXT NOT NULL DEFAULT 'USD',
                        latency_ms REAL NOT NULL,
                        outcome TEXT NOT NULL,
                        evidence_id TEXT,
                        prompt_stored TEXT,
                        response_stored TEXT,
                        created_at REAL NOT NULL
                    );
                    """)
                    if not db.pg_tables_ready(conn, "llm_model_registry"):
                        conn.execute("""
                        CREATE TABLE IF NOT EXISTS llm_model_registry (
                            registry_key TEXT PRIMARY KEY,
                            provider TEXT NOT NULL,
                            model_id TEXT NOT NULL,
                            context_window INTEGER NOT NULL DEFAULT 128000,
                            input_micro_per_1k INTEGER NOT NULL DEFAULT 500,
                            output_micro_per_1k INTEGER NOT NULL DEFAULT 1500,
                            data_policy TEXT NOT NULL DEFAULT 'STANDARD',
                            eval_score REAL NOT NULL DEFAULT 0.0,
                            capabilities_json TEXT NOT NULL DEFAULT '[]',
                            discovered_at REAL NOT NULL
                        );
                        """)
                conn.commit()
        except Exception as exc:
            logger.warning("LLMGatewayPort._ensure_tables skipped: %s: %s", type(exc).__name__, exc)

    @classmethod
    def list_supported_providers(cls) -> Tuple[str, ...]:
        return cls.SUPPORTED_PROVIDERS

    @staticmethod
    def validate_credential_material(provider: str, secret_value: str) -> None:
        low = str(secret_value or "").strip().lower()
        for marker in _CONSUMER_CREDENTIAL_MARKERS:
            if marker in low:
                raise ValueError(
                    f"Credential Policy Violation ({provider}): consumer chat subscription cookies/session tokens are prohibited. Supply official API or cloud credentials."
                )

    @staticmethod
    def validate_endpoint_policy(base_url: str) -> None:
        import urllib.parse
        parsed = urllib.parse.urlparse(str(base_url or "").strip())
        host = (parsed.hostname or "").lower()
        for forbidden in _CONSUMER_WEB_HOSTS:
            if host == forbidden or host.endswith(f".{forbidden}"):
                raise ValueError(
                    f"Endpoint Policy Violation: consumer chat web host '{host}' is prohibited; use official API endpoints only."
                )

    def discover_models(
        self,
        provider: str,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 10.0,
    ) -> List[Dict[str, Any]]:
        """Query a provider's live model-list API and persist discovered capabilities cleanly."""
        p = provider.strip().lower()
        if api_key:
            self.validate_credential_material(p, api_key)
        if base_url:
            self.validate_endpoint_policy(base_url)

        req_headers = {"Accept": "application/json", "User-Agent": "ZONATA-Model-Registry/1.0"}
        url = ""
        if p in ("openai", "xai", "openrouter", "openai_compatible", "vllm", "llamacpp", "local"):
            default_bases = {
                "openai": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                "xai": os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1"),
                "openrouter": os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
                "openai_compatible": os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL", ""),
                "vllm": os.environ.get("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"),
                "llamacpp": os.environ.get("LLAMACPP_BASE_URL", "http://127.0.0.1:8081/v1"),
            }
            resolved_base = (base_url or default_bases.get(p, "")).rstrip("/")
            if not resolved_base:
                return []
            self.validate_endpoint_policy(resolved_base)
            provider_key_env = {
                "openai": "OPENAI_API_KEY",
                "xai": "XAI_API_KEY",
                "openrouter": "OPENROUTER_API_KEY",
                "openai_compatible": "ZONATA_OPENAI_COMPAT_API_KEY",
                "vllm": "VLLM_API_KEY",
                "llamacpp": "LLAMACPP_API_KEY",
                "local": "LOCAL_LLM_API_KEY",
            }
            key = api_key or (os.environ.get(provider_key_env.get(p, ""), "") if p in provider_key_env else "")
            if key:
                self.validate_credential_material(p, key)
                req_headers["Authorization"] = f"Bearer {key}"
            url = f"{resolved_base}/models"
        elif p == "ollama":
            resolved_base = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")
            ollama_root = resolved_base[:-3] if resolved_base.endswith("/v1") else resolved_base
            self.validate_endpoint_policy(ollama_root)
            url = f"{ollama_root}/api/tags"
        elif p == "anthropic":
            key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
            if not key:
                return []
            self.validate_credential_material(p, key)
            req_headers["x-api-key"] = key
            req_headers["anthropic-version"] = "2023-06-01"
            url = (base_url or "https://api.anthropic.com/v1").rstrip("/") + "/models"
        elif p in ("google", "gemini"):
            key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
            if not key:
                return []
            self.validate_credential_material(p, key)
            req_headers["x-goog-api-key"] = key.strip()
            url = "https://generativelanguage.googleapis.com/v1beta/models"
        else:
            return []

        req = urllib.request.Request(url, headers=req_headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        raw_items = payload.get("data") or payload.get("models") or []
        discovered: List[Dict[str, Any]] = []
        now = time.time()
        with db.get_connection() as conn:
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or item.get("name") or "").replace("models/", "").strip()
                if not mid:
                    continue
                ctx_win = int(item.get("context_window") or item.get("inputTokenLimit") or 128000)
                try:
                    raw_price_in = int(item.get("price_in") or 0)
                except (TypeError, ValueError):
                    raw_price_in = 0
                try:
                    raw_price_out = int(item.get("price_out") or 0)
                except (TypeError, ValueError):
                    raw_price_out = 0
                # Missing/non-positive discovered prices stay unknown and are never
                # written into the global price catalogue as zero-cost rates.
                price_in = raw_price_in if raw_price_in > 0 else 0
                price_out = raw_price_out if raw_price_out > 0 else 0
                policy = "SOVEREIGN_LOCAL" if p in ("ollama", "vllm", "llamacpp", "local") else str(item.get("data_policy") or "STANDARD")
                rec = {
                    "registry_key": f"{p}:{mid}",
                    "provider": p,
                    "model_id": mid,
                    "context_window": ctx_win,
                    "input_micro_per_1k": price_in,
                    "output_micro_per_1k": price_out,
                    "data_policy": policy,
                    "eval_score": float(item.get("eval_score") or 0.0),
                }
                self._model_registry[rec["registry_key"]] = rec
                # Do NOT mutate global PRICE_CATALOG_MICRO_USD from discovered/caller-supplied
                # model lists — prevents cross-tenant price poisoning. Static catalog remains authoritative.
                conn.execute(
                    """
                    INSERT INTO llm_model_registry (
                        registry_key, provider, model_id, context_window,
                        input_micro_per_1k, output_micro_per_1k, data_policy, eval_score, capabilities_json, discovered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                    ON CONFLICT (registry_key) DO UPDATE SET
                        context_window = EXCLUDED.context_window,
                        input_micro_per_1k = EXCLUDED.input_micro_per_1k,
                        output_micro_per_1k = EXCLUDED.output_micro_per_1k,
                        data_policy = EXCLUDED.data_policy,
                        discovered_at = EXCLUDED.discovered_at
                    """,
                    (rec["registry_key"], p, mid, ctx_win, price_in, price_out, policy, rec["eval_score"], now),
                )
                discovered.append(rec)
            conn.commit()
        return discovered

    @staticmethod
    def evaluate_replacement(
        task_type: str,
        incumbent: Dict[str, Any],
        candidate: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Allow a cheaper model to replace a stronger one ONLY after clearing per-task quality thresholds."""
        thresh = TASK_EVAL_THRESHOLDS.get(task_type.lower(), TASK_EVAL_THRESHOLDS["default"])
        failures: List[str] = []
        for metric, min_val in thresh.items():
            if metric == "max_hallucination_rate":
                if float(candidate.get("hallucination_rate", 1.0)) > min_val:
                    failures.append(f"hallucination_rate {candidate.get('hallucination_rate')} > {min_val}")
            else:
                if float(candidate.get(metric, 0.0)) < min_val:
                    failures.append(f"{metric} {candidate.get(metric)} < {min_val}")

        cand_cost = float(candidate.get("cost_micro_usd", 0))
        inc_cost = float(incumbent.get("cost_micro_usd", 0))
        cheaper = cand_cost <= inc_cost
        approved = len(failures) == 0 and cheaper
        return {
            "approved": approved,
            "task_type": task_type,
            "incumbent_model": incumbent.get("model_id"),
            "candidate_model": candidate.get("model_id"),
            "cost_delta_micro_usd": cand_cost - inc_cost,
            "failures": failures,
        }

    def _get_circuit(self, provider: str) -> CircuitBreaker:
        if provider not in self._circuit_breakers:
            self._circuit_breakers[provider] = CircuitBreaker()
        return self._circuit_breakers[provider]

    def _has_configured_endpoint_or_key(self, provider: str) -> bool:
        p = str(provider or "").strip().lower()
        if p in ("sandbox", "sandbox_primary", "sandbox_fallback", "stub"):
            return True
        if p == "anthropic":
            return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
        if p == "openai":
            return bool(os.environ.get("OPENAI_API_KEY", "").strip())
        if p == "xai":
            return bool(os.environ.get("XAI_API_KEY", "").strip())
        if p in ("openrouter", "openrouter_free"):
            return bool(os.environ.get("OPENROUTER_API_KEY", "").strip())
        if p in ("google", "gemini", "gemini_free"):
            return bool((os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip())
        if p == "groq_free":
            return bool(os.environ.get("GROQ_API_KEY", "").strip())
        if p == "openai_compatible":
            return bool(os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL", "").strip())
        if p == "ollama":
            return bool(os.environ.get("OLLAMA_BASE_URL", "").strip())
        if p == "vllm":
            return bool(os.environ.get("VLLM_BASE_URL", "").strip())
        if p == "llamacpp":
            return bool(os.environ.get("LLAMACPP_BASE_URL", "").strip())
        if p == "local":
            return bool(os.environ.get("LOCAL_LLM_BASE_URL", "").strip())
        return False

    def _resolve_tier_config(self, tier: ModelTier) -> List[Tuple[str, str]]:
        """Resolves ordered (provider, model) fallback chain from env/discovered registry.

        Respects ``ZONATA_MODEL_COST_MODE=free_only`` and auto-selects configured
        provider API keys when ``ZONATA_LLM_TIER_*`` is unset.
        """
        env_key = f"ZONATA_LLM_TIER_{tier.value}"
        env_val = os.environ.get(env_key)

        if env_val:
            chain = []
            for item in env_val.split(","):
                if ":" in item:
                    p, m = item.strip().split(":", 1)
                    chain.append((p.lower(), m))
            if chain:
                return chain

        if os.environ.get("ZONATA_PREFER_DISCOVERED_MODELS") == "1" and self._model_registry:
            discovered = sorted(
                self._model_registry.values(),
                key=lambda r: (-float(r.get("eval_score") or 0.0), int(r.get("input_micro_per_1k") or 500)),
            )
            if tier == ModelTier.FAST and len(discovered) > 1:
                discovered = sorted(discovered, key=lambda r: int(r.get("input_micro_per_1k") or 500))
            if discovered:
                return [(r["provider"], r["model_id"]) for r in discovered[:2]]

        free_only = (os.environ.get("ZONATA_MODEL_COST_MODE") or "").strip().lower() == "free_only"
        detected: List[Tuple[str, str]] = []
        if (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip():
            detected.append(("google", (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()))
        if os.environ.get("OPENROUTER_API_KEY", "").strip():
            detected.append(("openrouter", (os.environ.get("OPENROUTER_MODEL") or "meta-llama/llama-3.3-70b-instruct:free").strip()))
        if os.environ.get("GROQ_API_KEY", "").strip():
            detected.append(("groq_free", (os.environ.get("GROQ_MODEL") or "llama-3.3-70b-versatile").strip()))
        if not free_only:
            if os.environ.get("ANTHROPIC_API_KEY", "").strip():
                detected.append(("anthropic", (os.environ.get("ANTHROPIC_MODEL") or "claude-sonnet-4-5").strip()))
            if os.environ.get("OPENAI_API_KEY", "").strip():
                detected.append(("openai", (os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()))
            if os.environ.get("XAI_API_KEY", "").strip():
                detected.append(("xai", (os.environ.get("XAI_MODEL") or "grok-2-latest").strip()))
        if os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL", "").strip():
            detected.append(("openai_compatible", (os.environ.get("ZONATA_OPENAI_COMPAT_MODEL") or "default").strip()))
        if os.environ.get("OLLAMA_BASE_URL", "").strip():
            detected.append(("ollama", (os.environ.get("OLLAMA_MODEL") or "llama3.2").strip()))
        if detected:
            return detected

        return DEFAULT_TIER_PROVIDER_CHAIN.get(tier, [("sandbox", "sandbox-stub")])

    @staticmethod
    def is_free_tier_provider(provider: str, model: str = "") -> bool:
        """Return True ONLY if ``provider`` is explicitly configured as free tier or local.

        Never assumes a provider/model is free from its model slug alone unless the
        operator explicitly lists that provider in ``ZONATA_FREE_TIER_PROVIDERS``
        (comma-separated, e.g. ``ZONATA_FREE_TIER_PROVIDERS=google,openrouter``).
        """
        p_norm = str(provider or "").strip().lower()
        if p_norm in ("ollama", "vllm", "llamacpp", "local"):
            return True
        raw = os.environ.get("ZONATA_FREE_TIER_PROVIDERS", "")
        configured = {tok.strip().lower() for tok in raw.split(",") if tok.strip()}
        if not configured:
            return False
        aliases = {p_norm}
        if p_norm in ("gemini", "gemini_free", "google"):
            aliases.update(("google", "gemini", "gemini_free"))
        elif p_norm in ("openrouter", "openrouter_free"):
            aliases.update(("openrouter", "openrouter_free"))
        elif p_norm in ("groq", "groq_free"):
            aliases.update(("groq", "groq_free"))
        if not (aliases & configured):
            return False
        if "openrouter" in aliases:
            m_low = str(model or "").strip().lower()
            return m_low == "openrouter/free" or ":free" in m_low
        return True

    def calculate_cost_micro_usd(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        *,
        provider: str = "",
        free_tier_configured: Optional[bool] = None,
    ) -> int:
        """Calculate cost in integer micro-USD.

        Returns 0 ONLY when the provider is explicitly configured as free tier
        (or local). Unknown models always use the conservative rate (3000, 15000).
        """
        is_free = (
            bool(free_tier_configured)
            if free_tier_configured is not None
            else (bool(provider) and self.is_free_tier_provider(provider, model))
        )
        if is_free:
            return 0
        rates = PRICE_CATALOG_MICRO_USD.get(model, (3000, 15000))  # conservative fallback
        if rates[0] <= 0 or rates[1] <= 0:
            rates = (3000, 15000)
        in_cost = (input_tokens * rates[0]) // 1000
        out_cost = (output_tokens * rates[1]) // 1000
        return max(0, in_cost + out_cost)

    @staticmethod
    def resolve_company_data_class(tenant_id: str, company_id: str) -> str:
        """Resolve a company's data class strictly from server-side DB records.

        NEVER reads request parameters or a global environment variable.
        Unknown, missing, blank, or invalid values ALWAYS fail closed to ``CONFIDENTIAL``.
        Only a company explicitly marked ``TEST`` in server-side records may use
        non-confidential models.
        """
        if not tenant_id or not company_id:
            return "CONFIDENTIAL"
        allowed = {"TEST", "REAL", "CONFIDENTIAL", "RESTRICTED"}
        try:
            with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
                # 1. Explicit company-scoped setting in settings_values
                try:
                    row = conn.execute(
                        """
                        SELECT value_json FROM settings_values
                        WHERE tenant_id = ? AND scope_type = 'company'
                          AND scope_id = ? AND setting_key = 'ai_tenant_data_class'
                        LIMIT 1
                        """,
                        (tenant_id, company_id),
                    ).fetchone()
                    if row and row[0] is not None:
                        val = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                        dc = str(val or "").strip().upper()
                        return dc if dc in allowed else "CONFIDENTIAL"
                except Exception:
                    pass
                # 2. Explicit company record companies.operating_rules JSON
                try:
                    crow = conn.execute(
                        """
                        SELECT operating_rules FROM companies
                        WHERE company_id = ? AND tenant_id = ?
                        LIMIT 1
                        """,
                        (company_id, tenant_id),
                    ).fetchone()
                    if crow and crow[0]:
                        rules = json.loads(crow[0]) if isinstance(crow[0], str) else crow[0]
                        if isinstance(rules, dict):
                            raw_dc = rules.get("ai_tenant_data_class") or rules.get("data_class")
                            if raw_dc is not None:
                                dc = str(raw_dc).strip().upper()
                                return dc if dc in allowed else "CONFIDENTIAL"
                except Exception:
                    pass
        except Exception:
            return "CONFIDENTIAL"
        return "CONFIDENTIAL"

    @staticmethod
    def seal_firewall_refusal(
        *,
        tenant_id: str,
        company_id: str,
        provider: str,
        model: str,
        data_class: str,
        reason: str,
        actor_id: str = "system:data_class_firewall",
    ) -> Optional[str]:
        """Persist an immutable refusal event to the tenant EvidenceLedger when REAL data hits a free/non-confidential model."""
        try:
            from core.tenancy import get_ledger

            if not tenant_id:
                return None
            ledger = get_ledger(tenant_id)
            pkg = ledger.seal_evidence(
                action_id="LLM_DATA_CLASS_FIREWALL_BLOCK",
                mission_id=f"fw_block_{uuid.uuid4().hex[:10]}",
                agent_id=actor_id,
                verifications=[],
                metadata={
                    "tenant_id": tenant_id,
                    "company_id": company_id,
                    "action_type": "LLM_DATA_CLASS_FIREWALL_BLOCK",
                    "data_class": data_class,
                    "provider": provider,
                    "model": model,
                    "reason": reason,
                    "blocked_setting": "ai_tenant_data_class",
                },
            )
            return getattr(pkg, "evidence_id", None) or getattr(pkg, "merkle_hash", None)
        except Exception:
            return None

    @staticmethod
    def _resolve_local_provider_base_url(provider_name: str) -> str:
        """Single source of truth for resolving local-provider URLs across dispatch & firewalls."""
        p = str(provider_name or "").strip().lower()
        return {
            "ollama": os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            "vllm": os.environ.get("VLLM_BASE_URL", "http://127.0.0.1:8000/v1"),
            "llamacpp": os.environ.get("LLAMACPP_BASE_URL", "http://127.0.0.1:8081/v1"),
            "local": os.environ.get("LOCAL_LLM_BASE_URL", os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")),
        }.get(p, "")

    @staticmethod
    def _is_verified_local_endpoint(base_url: str) -> bool:
        """Return True ONLY when base_url is empty (default localhost) or resolves solely to loopback/private IPs."""
        import ipaddress
        import socket
        import urllib.parse

        raw = str(base_url or "").strip()
        if not raw:
            return True
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").strip().lower()
        if not host:
            return False
        if host in ("localhost", "127.0.0.1", "::1"):
            return True
        try:
            ip = ipaddress.ip_address(host)
            return ip.is_loopback or ip.is_private
        except ValueError:
            pass
        try:
            infos = socket.getaddrinfo(host, None)
            if not infos:
                return False
            for info in infos:
                addr = info[4][0]
                ip = ipaddress.ip_address(addr)
                if not (ip.is_loopback or ip.is_private):
                    return False
            return True
        except Exception:
            return False

    @classmethod
    def enforce_data_class_firewall(
        cls,
        *,
        tenant_id: str,
        company_id: str,
        provider: str,
        model: str,
        data_class: str = "CONFIDENTIAL",
        zero_retention: bool = False,
        base_url: str = "",
        actor_id: str = "system:data_class_firewall",
    ) -> None:
        """Refuse non-TEST company data on free or non-confidential models and log to EvidenceLedger.

        Unknown, blank, or unrecognized ``data_class`` values ALWAYS fail closed to ``CONFIDENTIAL``.
        """
        dc = str(data_class or "CONFIDENTIAL").strip().upper() or "CONFIDENTIAL"
        p_norm = str(provider or "").strip().lower()
        m_low = str(model or "").strip().lower()
        if dc == "TEST":
            return

        from core.settings.presets import is_paid_model

        conf = PROVIDER_CONFIDENTIALITY_DEFAULTS.get(
            p_norm,
            {"confidentiality_tier": "NON_CONFIDENTIAL", "allows_real_data": False},
        )
        is_free_variant = (not is_paid_model(p_norm, m_low) and p_norm not in ("ollama", "local", "vllm", "llamacpp")) or ":free" in m_low or m_low == "openrouter/free"
        is_non_confidential = conf.get("confidentiality_tier") == "NON_CONFIDENTIAL"
        is_local = p_norm in ("ollama", "local", "vllm", "llamacpp")

        if is_local:
            eff_local_url = base_url or cls._resolve_local_provider_base_url(p_norm)
            if not cls._is_verified_local_endpoint(eff_local_url):
                reason = (
                    f"DATA_CLASS_POLICY_BLOCKED: Provider '{provider}' marked local does not resolve to a loopback/private host "
                    f"for {dc} company data."
                )
                cls.seal_firewall_refusal(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    provider=provider,
                    model=model,
                    data_class=dc,
                    reason=reason,
                    actor_id=actor_id,
                )
                raise DataPolicyViolationError(reason)

        if not is_local and (is_free_variant or is_non_confidential or (zero_retention and p_norm in ("embedded_free", "openrouter_free", "openrouter", "gemini_free", "groq_free"))):
            reason = (
                f"DATA_CLASS_POLICY_BLOCKED: Free or non-confidential models cannot process {dc} company data. "
                "Only a company explicitly marked 'TEST' via ai_tenant_data_class in server-side settings may use non-confidential models. "
                "Configure a local Ollama model or paid zero-retention provider instead."
            )
            cls.seal_firewall_refusal(
                tenant_id=tenant_id,
                company_id=company_id,
                provider=provider,
                model=model,
                data_class=dc,
                reason=reason,
                actor_id=actor_id,
            )
            raise DataPolicyViolationError(reason)

    def dispatch_http_completion(
        self,
        *,
        provider: str,
        model: str,
        messages: List[Dict[str, str]],
        api_key: str = "",
        base_url: str = "",
        max_tokens: int = 1000,
        temperature: float = 0.0,
        timeout: float = 30.0,
        max_429_retries: int = 2,
        extra_headers: Optional[Dict[str, str]] = None,
        reasoning_effort: Optional[str] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """Single HTTP completion dispatcher for all LLM providers with 429 Retry-After + jitter backoff."""
        p_clean = str(provider or "").strip().lower()
        if api_key:
            self.validate_credential_material(p_clean, api_key)
        if base_url:
            self.validate_endpoint_policy(base_url)

        def _post_with_429_backoff(url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Tuple[Dict[str, Any], Dict[str, str]]:
            attempts = max(1, int(max_429_retries or 0) + 1)
            for idx in range(attempts):
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        raw = resp.read().decode("utf-8", "replace")
                        hdrs = {k.lower(): v for k, v in (resp.headers.items() if resp.headers else [])}
                        return json.loads(raw), hdrs
                except urllib.error.HTTPError as exc:
                    err_body = ""
                    try:
                        err_body = exc.read().decode("utf-8", "replace")
                    except Exception:
                        err_body = str(exc)
                    err_clean = redact_secret_values(err_body, api_key)
                    if exc.code == 429:
                        ra_raw = exc.headers.get("Retry-After") if exc.headers else None
                        ra_val: Optional[float] = None
                        if ra_raw is not None:
                            try:
                                ra_val = max(0.0, float(str(ra_raw).strip()))
                            except ValueError:
                                ra_val = None
                        if idx + 1 < attempts:
                            wait_s = min(ra_val, 2.0) if ra_val is not None else min(0.15 * (idx + 1) + random.uniform(0.02, 0.12), 1.0)
                            if wait_s > 0:
                                time.sleep(wait_s)
                            continue
                        raise QuotaExhaustedError(
                            f"FREE_QUOTA_EXHAUSTED: Upstream HTTP 429 ({err_clean[:160]})",
                            retry_after=ra_val,
                            reset_at=None,
                        )
                    raise RuntimeError(f"HTTP_{exc.code}: {err_clean[:200]}")

        if p_clean == "ollama":
            url = (base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
            payload = {
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens},
            }
            data, _ = _post_with_429_backoff(url, payload, {"Content-Type": "application/json"})
            text = str((data.get("message") or {}).get("content") or data.get("response") or "")
            return text, {
                "prompt_tokens": int(data.get("prompt_eval_count", 0) or 0),
                "completion_tokens": int(data.get("eval_count", 0) or 0),
                "thinking_tokens": 0,
            }

        if p_clean in ("gemini_free", "gemini", "google"):
            if not str(api_key or "").strip():
                raise RuntimeError("GEMINI_KEY_MISSING")
            b_url = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
            sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
            user_text = "\n\n".join(m["content"] for m in messages if m.get("role") != "system")
            url = f"{b_url}/models/{model}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": user_text}]}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
            if sys_parts:
                payload["systemInstruction"] = {"parts": [{"text": "\n".join(sys_parts)}]}
            data, _ = _post_with_429_backoff(
                url,
                payload,
                {"Content-Type": "application/json", "x-goog-api-key": api_key.strip()},
            )
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            text = "".join(str(p.get("text") or "") for p in parts)
            um = data.get("usageMetadata") or {}
            return text, {
                "prompt_tokens": int(um.get("promptTokenCount", 0) or 0),
                "completion_tokens": int(um.get("candidatesTokenCount", 0) or 0),
                "thinking_tokens": int(um.get("thoughtsTokenCount", 0) or 0),
            }

        if p_clean == "anthropic":
            if not str(api_key or "").strip():
                raise RuntimeError("ANTHROPIC_KEY_MISSING")
            b_url = (base_url or "https://api.anthropic.com").rstrip("/")
            url = f"{b_url}/v1/messages" if not b_url.endswith("/v1/messages") else b_url
            sys_msgs = [m["content"] for m in messages if m.get("role") == "system"]
            non_sys = [m for m in messages if m.get("role") != "system"] or [{"role": "user", "content": ""}]
            payload: Dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": non_sys,
            }
            if sys_msgs:
                payload["system"] = "\n".join(sys_msgs)
            headers = {
                "x-api-key": api_key.strip(),
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            data, _ = _post_with_429_backoff(url, payload, headers)
            blocks = data.get("content") or []
            text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
            um = data.get("usage") or {}
            return text, {
                "prompt_tokens": int(um.get("input_tokens", 0) or 0),
                "completion_tokens": int(um.get("output_tokens", 0) or 0),
                "thinking_tokens": 0,
            }

        if p_clean in ("openrouter", "openrouter_free", "openai", "xai", "groq_free", "openai_compatible", "embedded_free", "vllm", "llamacpp", "local"):
            b_url = str(base_url or "").strip().rstrip("/")
            if p_clean in ("openrouter", "openrouter_free") and not b_url:
                b_url = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
            elif p_clean == "openai" and not b_url:
                b_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
            elif p_clean == "xai" and not b_url:
                b_url = os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1").rstrip("/")
            elif p_clean == "groq_free" and not b_url:
                b_url = "https://api.groq.com/openai/v1"
            elif p_clean == "embedded_free" and not b_url:
                b_url = "https://text.pollinations.ai/openai"
            if not b_url:
                raise RuntimeError(f"Base URL not configured for provider '{p_clean}'")
            if p_clean in ("openrouter", "openrouter_free", "openai", "xai", "groq_free") and not str(api_key or "").strip():
                raise RuntimeError(f"API key not configured for provider '{p_clean}'")
            self.validate_endpoint_policy(b_url)
            url = b_url if b_url.endswith("/chat/completions") else f"{b_url}/chat/completions"
            payload = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if reasoning_effort and p_clean in ("openrouter", "openrouter_free"):
                payload["reasoning"] = {"effort": reasoning_effort}
            headers = {"Content-Type": "application/json"}
            if str(api_key or "").strip():
                headers["Authorization"] = f"Bearer {api_key.strip()}"
            if p_clean in ("openrouter", "openrouter_free") and extra_headers:
                for hk, hv in extra_headers.items():
                    if hv:
                        headers[hk] = str(hv)
            data, resp_hdrs = _post_with_429_backoff(url, payload, headers)
            choices = data.get("choices") or []
            msg = (choices[0].get("message") or {}) if choices else {}
            text = str(msg.get("content") or "")
            usage = dict(data.get("usage") or {})
            details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
            thinking_tok = int(details.get("reasoning_tokens") or usage.get("reasoning_tokens") or 0)
            quota: Dict[str, Any] = {}
            for qk in ("x-ratelimit-remaining-tokens", "x-ratelimit-remaining-requests", "x-ratelimit-limit-requests"):
                if qk in resp_hdrs:
                    quota[qk] = resp_hdrs[qk]
            return text, {
                "prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                "thinking_tokens": thinking_tok,
                "remaining_quota": quota or None,
                "finish_reason": choices[0].get("finish_reason") if choices else None,
            }

        raise RuntimeError(f"Unsupported LLM provider '{provider}'")

    def _dispatch_raw(
        self,
        provider: str,
        model: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
        timeout: float = 30.0,
        allow_live_http: bool = False,
    ) -> Tuple[str, int, int]:
        """Low-level dispatch to individual provider endpoints.

        Returns (response_text, input_tokens, output_tokens).
        """
        is_test_mode = os.environ.get("ZONATA_TEST_MODE") == "1"
        provider_clean = provider.lower()

        if (is_test_mode and not allow_live_http) or provider_clean.startswith("sandbox") or provider_clean in ("stub",):
            if "concurrent" in prompt:
                time.sleep(0.05)
            tokens_in = max(1, len(prompt) // 4)
            tokens_out = 30
            if "fail_primary" in prompt and provider_clean in ("sandbox", "sandbox_primary"):
                raise RuntimeError(f"Simulated outage for provider {provider}")
            return f'{{"result": "sandbox_confirmed", "provider": "{provider}", "model": "{model}"}}', tokens_in, tokens_out

        # Route all live HTTP calls through the single dispatcher dispatch_http_completion()
        msgs: List[Dict[str, str]] = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        msgs.append({"role": "user", "content": prompt})

        if provider_clean == "anthropic":
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                raise RuntimeError("ANTHROPIC_API_KEY not configured")
            base_url = os.environ.get("ANTHROPIC_BASE_URL", "")
            text, usage = self.dispatch_http_completion(
                provider="anthropic", model=model, messages=msgs, api_key=api_key, base_url=base_url,
                max_tokens=max_tokens, temperature=temperature, timeout=timeout,
            )
            return text, int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)

        if provider_clean in ("openai", "xai", "openrouter", "openrouter_free", "groq_free", "openai_compatible", "vllm", "ollama", "llamacpp", "local"):
            cfg_map = {
                "openai": (os.environ.get("OPENAI_API_KEY", ""), os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")),
                "xai": (os.environ.get("XAI_API_KEY", ""), os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1")),
                "openrouter": (os.environ.get("OPENROUTER_API_KEY", ""), os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")),
                "openrouter_free": (os.environ.get("OPENROUTER_API_KEY", ""), os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")),
                "groq_free": (os.environ.get("GROQ_API_KEY", ""), os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")),
                "openai_compatible": (os.environ.get("ZONATA_OPENAI_COMPAT_API_KEY", ""), os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL", "")),
                "ollama": (os.environ.get("OLLAMA_API_KEY", "ollama-local"), self._resolve_local_provider_base_url("ollama")),
                "vllm": (os.environ.get("VLLM_API_KEY", "vllm-local"), self._resolve_local_provider_base_url("vllm")),
                "llamacpp": (os.environ.get("LLAMACPP_API_KEY", "llamacpp-local"), self._resolve_local_provider_base_url("llamacpp")),
                "local": ("local", self._resolve_local_provider_base_url("local")),
            }
            api_key, base_url = cfg_map[provider_clean]
            text, usage = self.dispatch_http_completion(
                provider=provider_clean, model=model, messages=msgs, api_key=api_key, base_url=base_url,
                max_tokens=max_tokens, temperature=temperature, timeout=timeout,
            )
            return text, int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)

        if provider_clean in ("google", "gemini", "gemini_free"):
            api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY not configured")
            base_url = os.environ.get("GEMINI_BASE_URL", "")
            text, usage = self.dispatch_http_completion(
                provider="google", model=model, messages=msgs, api_key=api_key, base_url=base_url,
                max_tokens=max_tokens, temperature=temperature, timeout=timeout,
            )
            return text, int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)

        raise RuntimeError(f"Unsupported or unconfigured LLM provider '{provider}'")

    @tenant_scoped
    def generate_with_provider(
        self,
        tenant_id: str,
        company_id: str,
        provider: str,
        model: str,
        tier: ModelTier,
        prompt: str,
        system_prompt: Optional[str] = None,
        entity_chain: Optional[List[Tuple[str, str]]] = None,
        mission_id: Optional[str] = None,
        task_id: Optional[str] = None,
        document_sensitivities: Optional[List[str]] = None,
        correlation_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
    ) -> LLMGenerationResult:
        """Dispatch through unified policy/budget/circuit gateway against an explicit live provider."""
        return self._execute_chain(
            tenant_id=tenant_id,
            company_id=company_id,
            tier=tier,
            chain=[(provider.lower(), model)],
            prompt=prompt,
            system_prompt=system_prompt,
            entity_chain=entity_chain,
            mission_id=mission_id,
            task_id=task_id,
            document_sensitivities=document_sensitivities,
            correlation_id=correlation_id,
            evidence_id=evidence_id,
            max_tokens=max_tokens,
            temperature=temperature,
            allow_live_http=True,
        )

    @tenant_scoped
    def generate(
        self,
        tenant_id: str,
        company_id: str,
        tier: ModelTier,
        prompt: str,
        system_prompt: Optional[str] = None,
        entity_chain: Optional[List[Tuple[str, str]]] = None,
        mission_id: Optional[str] = None,
        task_id: Optional[str] = None,
        document_sensitivities: Optional[List[str]] = None,
        correlation_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.0,
    ) -> LLMGenerationResult:
        """Execute a budgeted, traced, and policy-checked LLM generation turn."""
        is_test_mode = os.environ.get("ZONATA_TEST_MODE") == "1"
        env_name = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
        is_staging_or_prod = (
            env_name in ("staging", "production", "prod")
            or os.environ.get("ZONATA_STRICT_AUTH") == "1"
            or os.environ.get("ZONATA_PRODUCTION") == "1"
        )
        chain = self._resolve_tier_config(tier)
        pricing_provider, pricing_model = chain[0][0], chain[0][1]
        if is_test_mode and not is_staging_or_prod:
            chain = [("sandbox_primary", "sandbox-stub"), ("sandbox_fallback", "sandbox-stub")]
        elif not any(self._has_configured_endpoint_or_key(p) for p, _ in chain):
            return LLMGenerationResult(
                status=PortStatus.NOT_CONFIGURED,
                provider="not_configured",
                model="none",
                tier=tier,
                text="",
                input_tokens=0,
                output_tokens=0,
                cost_micro_usd=0,
                latency_ms=0.0,
                trace_id=f"tr_llm_{uuid.uuid4().hex[:12]}",
                sandbox=False,
                error="NOT_CONFIGURED: No LLM provider API key or endpoint configured.",
            )
        return self._execute_chain(
            tenant_id=tenant_id,
            company_id=company_id,
            tier=tier,
            chain=chain,
            prompt=prompt,
            system_prompt=system_prompt,
            entity_chain=entity_chain,
            mission_id=mission_id,
            task_id=task_id,
            document_sensitivities=document_sensitivities,
            correlation_id=correlation_id,
            evidence_id=evidence_id,
            max_tokens=max_tokens,
            temperature=temperature,
            allow_live_http=False,
            pricing_model_override=pricing_model,
            pricing_provider_override=pricing_provider,
        )

    def _execute_chain(
        self,
        *,
        tenant_id: str,
        company_id: str,
        tier: ModelTier,
        chain: List[Tuple[str, str]],
        prompt: str,
        system_prompt: Optional[str],
        entity_chain: Optional[List[Tuple[str, str]]],
        mission_id: Optional[str],
        task_id: Optional[str],
        document_sensitivities: Optional[List[str]],
        correlation_id: Optional[str],
        evidence_id: Optional[str],
        max_tokens: int,
        temperature: float,
        allow_live_http: bool,
        pricing_model_override: Optional[str] = None,
        pricing_provider_override: Optional[str] = None,
    ) -> LLMGenerationResult:
        start_time = time.time()
        trace_id = f"tr_llm_{uuid.uuid4().hex[:12]}"
        is_test_mode = os.environ.get("ZONATA_TEST_MODE") == "1"
        env_name = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
        is_staging_or_prod = (
            env_name in ("staging", "production", "prod")
            or os.environ.get("ZONATA_STRICT_AUTH") == "1"
            or os.environ.get("ZONATA_PRODUCTION") == "1"
        )
        primary_provider, primary_model = chain[0]
        est_input_tokens = max(1, len(prompt) // 4)

        # Resolve company data class STRICTLY from server-side DB records (unknown = CONFIDENTIAL)
        company_data_class = self.resolve_company_data_class(tenant_id, company_id)

        chain_levels = list(entity_chain or [("TENANT", tenant_id), ("COMPANY", company_id)])
        if mission_id and ("MISSION", mission_id) not in chain_levels:
            chain_levels.append(("MISSION", mission_id))
        if task_id and ("TASK", task_id) not in chain_levels:
            chain_levels.append(("TASK", task_id))

        if len(chain) == 1:
            tenant_model_policy.validate_dispatch(
                tenant_id=tenant_id,
                company_id=company_id,
                provider=chain[0][0],
                document_sensitivities=document_sensitivities,
            )

        last_error = None
        fallback_used = False

        for idx, (provider, model) in enumerate(chain):
            cb = self._get_circuit(provider)
            if not cb.is_available():
                logger.warning(f"Circuit breaker OPEN for provider '{provider}'; failing over to next in tier.")
                fallback_used = True
                continue

            reservation_id: Optional[str] = None
            try:
                p_low = str(provider or "").strip().lower()
                m_low = str(model or "").strip().lower()
                is_inproc_sandbox = (
                    p_low in ("sandbox", "sandbox_primary", "sandbox_fallback", "stub")
                    and is_test_mode and not is_staging_or_prod and not allow_live_http
                )
                if not is_inproc_sandbox:
                    self.enforce_data_class_firewall(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        provider=provider,
                        model=model,
                        data_class=company_data_class,
                    )
                cost_mode = (os.environ.get("ZONATA_MODEL_COST_MODE") or "").strip().lower()
                if cost_mode == "free_only" and not is_inproc_sandbox:
                    from core.settings.presets import is_paid_model
                    is_or_paid = p_low.startswith("openrouter") and m_low != "openrouter/free" and ":free" not in m_low
                    if is_paid_model(p_low, m_low) or is_or_paid:
                        raise DataPolicyViolationError(
                            f"FREE_ONLY_POLICY_BLOCKED: Model '{provider}:{model}' is blocked under ZONATA_MODEL_COST_MODE=free_only."
                        )
                tenant_model_policy.validate_dispatch(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    provider=provider,
                    document_sensitivities=document_sensitivities,
                )
                # Enforce canonical Step 3 data_flow_matrix for classified documents (fail closed).
                if document_sensitivities is not None and not is_inproc_sandbox:
                    if isinstance(document_sensitivities, (str, bytes)):
                        raise DataPolicyViolationError(
                            "DATA_FLOW_MATRIX_DENIED: document_sensitivities must be a list/sequence, not a string."
                        )
                    from core.security.data_flow_matrix import (
                        DataClass as _DFClass,
                        DataDestination as _DFDest,
                        FlowAction as _DFAction,
                        evaluate_data_flow as _eval_df,
                    )
                    _is_verified_local = (
                        p_low in ("ollama", "vllm", "llamacpp", "local")
                        and self._is_verified_local_endpoint(self._resolve_local_provider_base_url(p_low))
                    )
                    _dest = _DFDest.LOCAL_MODEL if _is_verified_local else _DFDest.HOSTED_MODEL
                    _sens_map = {
                        "PUBLIC": _DFClass.PUBLIC,
                        "INTERNAL": _DFClass.INTERNAL,
                        "CREDENTIALS": _DFClass.CREDENTIALS,
                        "SECRET": _DFClass.CREDENTIALS,
                        "PII": _DFClass.PII,
                        "RESTRICTED": _DFClass.RESTRICTED_FINANCIAL,
                        "RESTRICTED_FINANCIAL": _DFClass.RESTRICTED_FINANCIAL,
                        "HIGHLY_RESTRICTED": _DFClass.RESTRICTED_FINANCIAL,
                        "CONFIDENTIAL": _DFClass.CONFIDENTIAL_BUSINESS,
                        "CONFIDENTIAL_BUSINESS": _DFClass.CONFIDENTIAL_BUSINESS,
                    }
                    for _s in document_sensitivities:
                        _su = str(_s).strip().upper()
                        _dfc = _sens_map.get(_su)
                        if _dfc is None:
                            raise DataPolicyViolationError(
                                f"DATA_FLOW_MATRIX_DENIED: unrecognized sensitivity label '{_su}' fails closed."
                            )
                        _act, _df_reason = _eval_df(_dfc, _dest)
                        if _act != _DFAction.ALLOW:
                            raise DataPolicyViolationError(f"DATA_FLOW_MATRIX_DENIED: {_df_reason}")

                # Reserve the worst-case cost of THIS attempt immediately before any
                # network call, so a fallback provider cannot exceed the mission budget.
                attempt_cost_micro_usd = self.calculate_cost_micro_usd(
                    (pricing_model_override or model) if idx == 0 else model,
                    est_input_tokens,
                    max_tokens,
                    provider=(pricing_provider_override or provider) if idx == 0 else provider,
                )
                reservation_id = llm_budget_manager.reserve(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    entity_chain=chain_levels,
                    max_cost_micro_usd=attempt_cost_micro_usd,
                    mission_id=mission_id,
                    task_id=task_id,
                )

                t0 = time.perf_counter()
                text, in_tok, out_tok = self._dispatch_raw(
                    provider=provider,
                    model=model,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    allow_live_http=allow_live_http,
                )
                latency_ms = (time.perf_counter() - t0) * 1000.0

                actual_cost_micro_usd = self.calculate_cost_micro_usd(model, in_tok, out_tok, provider=provider)
                cb.record_success()

                llm_budget_manager.settle(
                    reservation_id=reservation_id,
                    actual_cost_micro_usd=actual_cost_micro_usd,
                    entity_chain=chain_levels,
                    tenant_id=tenant_id,
                    company_id=company_id,
                )
                reservation_id = None

                self._record_trace(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    trace_id=trace_id,
                    correlation_id=correlation_id,
                    tier=tier.value,
                    provider=provider,
                    model=model,
                    prompt_hash=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_micro_usd=actual_cost_micro_usd,
                    latency_ms=latency_ms,
                    outcome="OK",
                    evidence_id=evidence_id,
                )

                return LLMGenerationResult(
                    status=PortStatus.OK,
                    provider=provider,
                    model=model,
                    tier=tier,
                    text=text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_micro_usd=actual_cost_micro_usd,
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    sandbox=(is_test_mode and not allow_live_http) or provider.startswith("sandbox"),
                    fallback_used=fallback_used or (idx > 0),
                )

            except (DataPolicyViolationError, ValueError, BudgetExhaustionError):
                if reservation_id:
                    llm_budget_manager.release(
                        reservation_id, entity_chain=chain_levels, tenant_id=tenant_id, company_id=company_id
                    )
                raise

            except Exception as e:
                if reservation_id:
                    llm_budget_manager.release(
                        reservation_id, entity_chain=chain_levels, tenant_id=tenant_id, company_id=company_id
                    )
                cb.record_failure()
                last_error = str(e)
                fallback_used = True
                logger.warning(f"LLM dispatch failed on provider '{provider}': {e}. Attempting fallback...")

        latency_ms = (time.time() - start_time) * 1000.0

        self._record_trace(
            tenant_id=tenant_id,
            company_id=company_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            tier=tier.value,
            provider="none",
            model="none",
            prompt_hash=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            input_tokens=0,
            output_tokens=0,
            cost_micro_usd=0,
            latency_ms=latency_ms,
            outcome="FAILED",
            evidence_id=evidence_id,
        )

        return LLMGenerationResult(
            status=PortStatus.FAILED,
            provider="all_failed",
            model="none",
            tier=tier,
            text="",
            input_tokens=0,
            output_tokens=0,
            cost_micro_usd=0,
            latency_ms=latency_ms,
            trace_id=trace_id,
            sandbox=is_test_mode,
            fallback_used=True,
            error=last_error or "All providers in tier fallback chain failed."
        )

    @tenant_scoped
    def generate_structured(
        self,
        tenant_id: str,
        company_id: str,
        tier: ModelTier,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
        entity_chain: Optional[List[Tuple[str, str]]] = None,
        mission_id: Optional[str] = None,
        task_id: Optional[str] = None,
        document_sensitivities: Optional[List[str]] = None,
        correlation_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
        max_tokens: int = 1000,
    ) -> Tuple[T, LLMGenerationResult]:
        """Generate typed, schema-validated proposal with exactly ONE self-correction retry.
        
        Enforces Rule 16: If validation fails twice, fails closed with LLMOutputValidationError.
        """
        raw_schema = (
            schema.model_json_schema()
            if hasattr(schema, "model_json_schema")
            else schema.schema()
        )
        schema_json = json.dumps(raw_schema)
        typed_prompt = (
            f"{prompt}\n\n"
            f"You MUST output strictly a JSON object conforming to this JSON Schema:\n"
            f"{schema_json}\n"
            f"Output JSON only. Do not wrap in markdown or add conversational filler."
        )

        # First Attempt
        res = self.generate(
            tenant_id=tenant_id,
            company_id=company_id,
            tier=tier,
            prompt=typed_prompt,
            system_prompt=system_prompt,
            entity_chain=entity_chain,
            mission_id=mission_id,
            task_id=task_id,
            document_sensitivities=document_sensitivities,
            correlation_id=correlation_id,
            evidence_id=evidence_id,
            max_tokens=max_tokens,
        )

        if res.status != PortStatus.OK:
            raise LLMOutputValidationError(
                schema_name=schema.__name__,
                raw_output=res.text,
                validation_error=res.error or "Underlying model generation failed."
            )

        parsed, error = parse_and_validate(res.text, schema)
        if parsed is not None:
            return parsed, res

        # Single Self-Correction Retry with Validation Error
        logger.info(f"Schema validation failed on attempt 1: {error}. Retrying once...")
        retry_prompt = (
            f"{typed_prompt}\n\n"
            f"[PREVIOUS ATTEMPT FAILED SCHEMA VALIDATION]\n"
            f"Your previous output was:\n{res.text}\n"
            f"Validation error:\n{error}\n"
            f"Please correct the errors and return ONLY the valid JSON object."
        )

        retry_res = self.generate(
            tenant_id=tenant_id,
            company_id=company_id,
            tier=tier,
            prompt=retry_prompt,
            system_prompt=system_prompt,
            entity_chain=entity_chain,
            mission_id=mission_id,
            task_id=task_id,
            document_sensitivities=document_sensitivities,
            correlation_id=correlation_id,
            evidence_id=evidence_id,
            max_tokens=max_tokens,
        )

        if retry_res.status != PortStatus.OK:
            raise LLMOutputValidationError(
                schema_name=schema.__name__,
                raw_output=retry_res.text,
                validation_error=retry_res.error or "Retry model generation failed."
            )

        retry_parsed, retry_error = parse_and_validate(retry_res.text, schema)
        if retry_parsed is not None:
            return retry_parsed, retry_res

        # Fail closed
        raise LLMOutputValidationError(
            schema_name=schema.__name__,
            raw_output=retry_res.text,
            validation_error=retry_error or "Output failed schema validation after retry."
        )

    @tenant_scoped
    def _record_trace(
        self,
        tenant_id: str,
        company_id: str,
        trace_id: str,
        correlation_id: Optional[str],
        tier: str,
        provider: str,
        model: str,
        prompt_hash: str,
        input_tokens: int,
        output_tokens: int,
        cost_micro_usd: int,
        latency_ms: float,
        outcome: str,
        evidence_id: Optional[str],
    ):
        """Record model call trace strictly avoiding secret leakage (Rule 10)."""
        now = time.time()
        call_id = f"mc_{uuid.uuid4().hex[:12]}"
        prompt_id = "prompt.unregistered"

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO model_calls (
                call_id, tenant_id, company_id, trace_id, correlation_id, tier,
                provider, model, prompt_id, prompt_hash, input_tokens, output_tokens,
                cost_micro_usd, currency, latency_ms, outcome, evidence_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'USD', ?, ?, ?, ?)
            """, (
                call_id, tenant_id, company_id, trace_id, correlation_id, tier,
                provider, model, prompt_id, prompt_hash, input_tokens, output_tokens,
                cost_micro_usd, latency_ms, outcome, evidence_id, now
            ))
            conn.commit()

    def probe(self) -> ProviderResult:
        """Harmless capability truth probe reporting active providers, tiers, and fallback health."""
        t0 = time.perf_counter()
        is_test_mode = os.environ.get("ZONATA_TEST_MODE") == "1"
        env_name = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
        is_staging_or_prod = (
            env_name in ("staging", "production", "prod")
            or os.environ.get("ZONATA_STRICT_AUTH") == "1"
            or os.environ.get("ZONATA_PRODUCTION") == "1"
        )
        allow_degraded = os.environ.get("ZONATA_ALLOW_DEGRADED") == "1"

        key_map = {
            "openai": os.environ.get("OPENAI_API_KEY"),
            "anthropic": os.environ.get("ANTHROPIC_API_KEY"),
            "gemini": os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
            "google": os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"),
            "xai": os.environ.get("XAI_API_KEY"),
            "openrouter": os.environ.get("OPENROUTER_API_KEY"),
            "openai_compatible": (
                os.environ.get("ZONATA_OPENAI_COMPAT_API_KEY")
                or os.environ.get("OPENAI_COMPATIBLE_API_KEY")
            ),
        }
        compat_base_url = (
            os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL")
            or os.environ.get("OPENAI_COMPATIBLE_BASE_URL")
            or ""
        ).strip()
        local_url_map = {
            "ollama": os.environ.get("OLLAMA_BASE_URL") or os.environ.get("OLLAMA_HOST"),
            "vllm": os.environ.get("VLLM_BASE_URL"),
            "llamacpp": os.environ.get("LLAMACPP_BASE_URL"),
            "local": os.environ.get("LOCAL_LLM_BASE_URL") or os.environ.get("OLLAMA_BASE_URL"),
        }

        explicit_provider = (
            os.environ.get("ZONATA_LLM_PROVIDER")
            or os.environ.get("ZONATA_MODEL_PROVIDER")
            or ""
        ).strip().lower()
        explicit_valid = False
        if explicit_provider:
            if explicit_provider in local_url_map:
                if is_staging_or_prod and not local_url_map[explicit_provider]:
                    return NotConfiguredProvider(
                        "llm",
                        f"No endpoint configured for local LLM provider '{explicit_provider}'"
                    ).probe()
                if local_url_map[explicit_provider]:
                    self.validate_endpoint_policy(local_url_map[explicit_provider])
                explicit_valid = True
            elif explicit_provider == "openai_compatible":
                if not compat_base_url:
                    return NotConfiguredProvider(
                        "llm",
                        "No endpoint base URL configured for openai_compatible"
                    ).probe()
                self.validate_endpoint_policy(compat_base_url)
                if key_map["openai_compatible"]:
                    self.validate_credential_material(explicit_provider, key_map["openai_compatible"])
                explicit_valid = True
            elif explicit_provider == "embedded_free":
                if is_staging_or_prod:
                    return NotConfiguredProvider(
                        "llm",
                        "embedded_free default egress is disabled in staging/production"
                    ).probe()
                explicit_valid = True
            elif explicit_provider in key_map and key_map[explicit_provider]:
                self.validate_credential_material(explicit_provider, key_map[explicit_provider])
                explicit_valid = True
            else:
                return NotConfiguredProvider(
                    "llm",
                    f"No API key or verified endpoint configured for LLM provider '{explicit_provider}'"
                ).probe()

        planner_chain = self._resolve_tier_config(ModelTier.PLANNER)
        primary_p, primary_m = planner_chain[0]
        if explicit_valid and explicit_provider:
            primary_p = "google" if explicit_provider == "gemini" else explicit_provider
            primary_m = os.environ.get("ZONATA_LLM_MODEL") or primary_m

        if is_test_mode and not is_staging_or_prod and explicit_provider != "embedded_free":
            return ProviderResult(
                status=PortStatus.SANDBOX,
                provider="sandbox_llm_gateway",
                provider_ref="sandbox_tiers_active",
                sandbox=True,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                cost=0.0,
                metadata={
                    "tiers": [t.value for t in ModelTier],
                    "primary_provider": primary_p,
                    "primary_model": primary_m,
                    "sandbox": True
                }
            )

        if primary_p == "embedded_free":
            if is_staging_or_prod:
                return NotConfiguredProvider(
                    "llm",
                    "No model provider configured for staging/production"
                ).probe()
            return ProviderResult(
                status=PortStatus.DEGRADED,
                provider="embedded_free",
                provider_ref="heuristic_rule_engine",
                sandbox=True,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                cost=0.0,
                metadata={"degraded": True, "note": "Embedded free rule engine active"}
            )

        # Check API key / endpoint configuration across all supported providers
        has_key = False
        if primary_p == "openai_compatible":
            if compat_base_url:
                self.validate_endpoint_policy(compat_base_url)
                if key_map["openai_compatible"]:
                    self.validate_credential_material(primary_p, key_map["openai_compatible"])
                has_key = True
        elif primary_p in key_map and key_map[primary_p]:
            self.validate_credential_material(primary_p, key_map[primary_p])
            has_key = True
        elif primary_p in local_url_map and (local_url_map[primary_p] or not is_staging_or_prod):
            has_key = True

        # Check if ANY fallback in the chain is configured before declaring NOT_CONFIGURED
        if not has_key:
            for cand_p, cand_m in planner_chain:
                if cand_p == "openai_compatible" and compat_base_url:
                    self.validate_endpoint_policy(compat_base_url)
                    primary_p, primary_m, has_key = cand_p, cand_m, True
                    break
                if cand_p in key_map and key_map[cand_p]:
                    self.validate_credential_material(cand_p, key_map[cand_p])
                    primary_p, primary_m, has_key = cand_p, cand_m, True
                    break
                if cand_p in local_url_map and local_url_map[cand_p]:
                    primary_p, primary_m, has_key = cand_p, cand_m, True
                    break

        if not has_key:
            return NotConfiguredProvider("llm", f"API keys not configured for primary provider '{primary_p}'").probe()

        return ProviderResult(
            status=PortStatus.OK,
            provider=primary_p,
            provider_ref=f"llm_{primary_p}_{primary_m}",
            sandbox=False,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            cost="UNMEASURED",
            metadata={
                "primary_model": primary_m,
                "tiers": [t.value for t in ModelTier],
                "supported_providers": sorted(set(list(key_map.keys()) + list(local_url_map.keys()))),
                "circuit_status": self._get_circuit(primary_p).state
            }
        )

    @classmethod
    def routing_authority_report(cls) -> Dict[str, Any]:
        return {
            "authority": "core.ports.llm.llm_gateway",
            "facade": "core.llm_runtime.llm_runtime",
            "retired_routers": list(RETIRED_ROUTERS),
            "supported_providers": list(cls.SUPPORTED_PROVIDERS),
            "checked_on": OPENROUTER_FACTS["checked_on"],
        }


# Global instance & registration
llm_gateway = LLMGatewayPort()
port_registry.register("llm", llm_gateway)
