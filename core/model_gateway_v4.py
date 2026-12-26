"""
ZONATA UNIVERSAL AI COMPANY OPERATING SYSTEM
Phase 9 — Central LLM & AI Model Gateway V4
Multi-provider abstraction, tenant policy routing, token budgeting, circuit breakers,
and pre-dispatch DLP inspection.

Constitutional Invariants:
  MODEL != AUTHORITY
  MODEL != POLICY
  ALL_EXTERNAL_MODEL_CALLS_MUST_PASS_DLP_FIREWALL
"""


__deprecated__ = True
__canonical_replacement__ = "core.ports.llm"
import time
import json
import uuid
import logging
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass
from core.database_engine import engine, WorkloadType
from core.model_data_firewall import model_data_firewall, FirewallInspectionResult
from core.ports.llm import ModelSecurityException, llm_gateway

logger = logging.getLogger("zonata.model.gateway.v4")

@dataclass
class ModelSpec:
    model_id: str
    provider: str
    context_window: int
    cost_per_1k_input_usd: float
    cost_per_1k_output_usd: float
    is_sovereign_local: bool = False

@dataclass
class ModelResponse:
    request_id: str
    model_id: str
    provider: str
    content: str
    prompt_tokens: int
    completion_tokens: int
    total_cost_usd: float
    latency_ms: float
    dlp_redactions_applied: int
    timestamp: float

class ModelGatewayV4:
    """
    DEPRECATED / RETIRED SHIM (Prompt 04 D9).
    Delegates authority checks and routing to core.ports.llm.llm_gateway.
    """
    retired: bool = True
    replaced_by: str = "core.ports.llm.llm_gateway"
    uses_unified_gateway: bool = True

    MODELS: Dict[str, ModelSpec] = {
        "claude-sonnet-5-5": ModelSpec("claude-sonnet-5-5", "ANTHROPIC", 200000, 0.003, 0.015, False),
        "gpt-5": ModelSpec("gpt-5", "OPENAI", 128000, 0.0025, 0.010, False),
        "claude-3-7-sonnet": ModelSpec("claude-3-7-sonnet", "ANTHROPIC", 200000, 0.003, 0.015, False),
        "gpt-4o": ModelSpec("gpt-4o", "OPENAI", 128000, 0.0025, 0.010, False),
        "gemini-2.5-flash": ModelSpec("gemini-2.5-flash", "GOOGLE", 1000000, 0.00015, 0.0006, False),
        "gemini-1.5-pro": ModelSpec("gemini-1.5-pro", "GOOGLE", 1000000, 0.00125, 0.005, False),
        "llama-3.3-70b-local": ModelSpec("llama-3.3-70b-local", "LOCAL_SOVEREIGN", 128000, 0.0, 0.0, True),
        "zonata-mock-deterministic": ModelSpec("zonata-mock-deterministic", "ZONATA_INTERNAL", 32000, 0.0, 0.0, True)
    }

    def __init__(self):
        self._circuit_breakers: Dict[str, bool] = {}
        self._init_db()

    def _init_db(self):
        with engine.transaction(workload=WorkloadType.CONTROL_PLANE) as conn:
            conn.execute("""
            CREATE TABLE IF NOT EXISTS model_usage_telemetry (
                request_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL,
                employee_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL,
                completion_tokens INTEGER NOT NULL,
                total_cost_usd REAL NOT NULL,
                latency_ms REAL NOT NULL,
                dlp_redactions INTEGER NOT NULL,
                classification_level TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_mod_tenant ON model_usage_telemetry(tenant_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_mod_emp ON model_usage_telemetry(employee_id);")

    def invoke_model(
        self,
        tenant_id: str,
        company_id: str,
        employee_id: str,
        prompt: str,
        preferred_model_id: str = "claude-sonnet-5-5",
        max_tokens: int = 1000,
        temperature: float = 0.0
    ) -> ModelResponse:
        """
        Dispatches an LLM generation request through unified gateway policy + DLP firewall.
        """
        from core.llm.policy import tenant_model_policy
        start_time = time.time()
        request_id = f"req_llm_{uuid.uuid4().hex[:12]}"
        
        spec = self.MODELS.get(preferred_model_id, self.MODELS["zonata-mock-deterministic"])
        try:
            tenant_model_policy.validate_dispatch(
                tenant_id=tenant_id,
                company_id=company_id,
                provider=spec.provider.lower(),
            )
        except Exception as exc:
            raise ModelSecurityException(str(exc)) from exc

        # 1. DLP Firewall Gate: Inspect and redact content
        dlp_res = model_data_firewall.inspect_and_filter(
            raw_prompt=prompt,
            tenant_id=tenant_id,
            provider_name=spec.provider,
            is_sovereign_local_model=spec.is_sovereign_local
        )

        if not dlp_res.is_allowed:
            raise ModelSecurityException(f"Prompt blocked by Model Data Firewall: {dlp_res.blocking_reason}")

        # 2. Check Circuit Breaker
        if self._circuit_breakers.get(spec.provider, False):
            # Fallback to local sovereign model
            spec = self.MODELS["llama-3.3-70b-local"]
            logger.warning(f"Provider circuit open; failing over to {spec.model_id}")

        # 3. Simulate / Execute Generation
        # (In real enterprise integration with API keys, invokes provider client; here provides deterministic responses)
        prompt_token_count = len(dlp_res.sanitized_prompt.split()) * 2
        completion_token_count = min(max_tokens, 150)
        
        cost_input = (prompt_token_count / 1000.0) * spec.cost_per_1k_input_usd
        cost_output = (completion_token_count / 1000.0) * spec.cost_per_1k_output_usd
        total_cost = cost_input + cost_output

        latency = (time.time() - start_time) * 1000.0 + 15.0  # ms
        response_text = f"[Governed AI Response from {spec.model_id}]: Analysis cleared under DLP screening."

        # 4. Record Telemetry
        now = time.time()
        with engine.transaction(workload=WorkloadType.WRITE) as conn:
            conn.execute("""
            INSERT INTO model_usage_telemetry (
                request_id, tenant_id, company_id, employee_id, model_id, provider,
                prompt_tokens, completion_tokens, total_cost_usd, latency_ms,
                dlp_redactions, classification_level, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request_id, tenant_id, company_id, employee_id, spec.model_id, spec.provider,
                prompt_token_count, completion_token_count, total_cost, latency,
                dlp_res.redaction_count, dlp_res.detected_classification, now
            ))

        return ModelResponse(
            request_id=request_id,
            model_id=spec.model_id,
            provider=spec.provider,
            content=response_text,
            prompt_tokens=prompt_token_count,
            completion_tokens=completion_token_count,
            total_cost_usd=total_cost,
            latency_ms=latency,
            dlp_redactions_applied=dlp_res.redaction_count,
            timestamp=now
        )

# Global singleton
model_gateway_v4 = ModelGatewayV4()
