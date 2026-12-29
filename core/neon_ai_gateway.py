"""
ZONATA Enterprise SaaS — Neon AI Gateway Client
Provides model routing, chat completions, and text embeddings via Databricks-backed
Neon AI Gateway, scoped to the active Neon database branch.
"""

import os
import sys
import json
import urllib.request
import urllib.error
from typing import Optional, Dict, Any, List

from core.neon_env import get_neon_ai_gateway_base_url, get_neon_ai_gateway_token


class NeonAIGatewayClient:
    """Client for routing frontier LLM and embedding requests through Neon AI Gateway."""

    def __init__(self):
        pass

    @property
    def base_url(self) -> str:
        return get_neon_ai_gateway_base_url()

    @property
    def token(self) -> str:
        return get_neon_ai_gateway_token()

    def is_configured(self) -> bool:
        return bool(self.base_url and self.token)

    def get_status(self) -> Dict[str, Any]:
        """Return diagnostic status of AI Gateway integration."""
        configured = self.is_configured()
        return {
            "configured": configured,
            "provider": "Neon AI Gateway (Databricks)",
            "base_url": self.base_url if configured else None,
            "tier_support": "Neon Paid Plans (Pro, Scale, Enterprise)",
            "free_tier_status": "Disabled on Free plan. Requires upgrading organization billing to provision on branch.",
            "supported_models": [
                "claude-sonnet-4-6",
                "gpt-5-mini",
                "gemini-3-flash",
                "databricks-meta-llama-3-3-70b-instruct"
            ]
        }

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: str = "gpt-5-mini",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        *,
        tenant_id: str = "",
        company_id: str = "",
        mission_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send chat completion strictly through ``llm_gateway`` (data-class firewall, budget, endpoint policy)."""
        if not self.is_configured():
            return {
                "success": False,
                "error": "Neon AI Gateway is not provisioned on this Free plan branch (requires paid upgrade).",
                "status": self.get_status(),
            }
        if not tenant_id or not company_id:
            return {
                "success": False,
                "code": "MISSING_TENANT_CONTEXT",
                "error": "tenant_id and company_id are required to route Neon AI Gateway through llm_gateway.",
            }

        from core.llm.budget import BudgetExhaustionError, llm_budget_manager
        from core.ports.llm import DataPolicyViolationError, llm_gateway

        try:
            dc = llm_gateway.resolve_company_data_class(tenant_id, company_id)
            llm_gateway.enforce_data_class_firewall(
                tenant_id=tenant_id,
                company_id=company_id,
                provider="openai_compatible",
                model=model,
                data_class=dc,
            )
            llm_gateway.validate_endpoint_policy(self.base_url)
            cost_mode = (os.environ.get("ZONATA_MODEL_COST_MODE") or "").strip().lower()
            if cost_mode == "free_only":
                from core.settings.presets import is_paid_model
                if is_paid_model("openai", model) or not llm_gateway.is_free_tier_provider("openai_compatible", model):
                    raise DataPolicyViolationError(
                        f"FREE_ONLY_POLICY_BLOCKED: Neon AI Gateway model '{model}' blocked under free_only."
                    )
            est_in = max(1, sum(len(str(m.get("content") or "")) for m in messages) // 4)
            est_cost = llm_gateway.calculate_cost_micro_usd(model, est_in, max_tokens, provider="openai_compatible")
            chain_levels = [("TENANT", tenant_id), ("COMPANY", company_id)]
            if mission_id:
                chain_levels.append(("MISSION", mission_id))
            rid = llm_budget_manager.reserve(
                tenant_id=tenant_id,
                company_id=company_id,
                entity_chain=chain_levels,
                max_cost_micro_usd=est_cost,
                mission_id=mission_id,
            )
            try:
                base_v1 = self.base_url.rstrip("/")
                if not base_v1.endswith("/v1"):
                    base_v1 = f"{base_v1}/v1"
                text, usage = llm_gateway.dispatch_http_completion(
                    provider="openai_compatible",
                    model=model,
                    messages=messages,
                    api_key=self.token,
                    base_url=base_v1,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=45.0,
                )
            except Exception:
                llm_budget_manager.release(rid, entity_chain=chain_levels, tenant_id=tenant_id, company_id=company_id)
                raise
            actual_cost = llm_gateway.calculate_cost_micro_usd(
                model,
                int(usage.get("prompt_tokens", 0) or 0),
                int(usage.get("completion_tokens", 0) or 0),
                provider="openai_compatible",
            )
            llm_budget_manager.settle(
                reservation_id=rid,
                actual_cost_micro_usd=actual_cost,
                entity_chain=chain_levels,
                tenant_id=tenant_id,
                company_id=company_id,
            )
            return {
                "success": True,
                "data": {
                    "model": model,
                    "choices": [{"message": {"role": "assistant", "content": text}}],
                    "usage": usage,
                    "cost_micro_usd": actual_cost,
                },
            }
        except DataPolicyViolationError as exc:
            code = "FREE_ONLY_POLICY_BLOCKED" if "FREE_ONLY_POLICY_BLOCKED" in str(exc) else "DATA_CLASS_POLICY_BLOCKED"
            return {"success": False, "code": code, "error": str(exc)}
        except BudgetExhaustionError as exc:
            return {"success": False, "code": "MISSION_BUDGET_EXCEEDED", "error": str(exc)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def embeddings(
        self,
        input_text: str,
        model: str = "text-embedding-3-small",
        *,
        tenant_id: str = "",
        company_id: str = "",
    ) -> Dict[str, Any]:
        """Generate text embeddings via ``llm_gateway`` policy gates (blocked in production without tenant scope)."""
        if not self.is_configured():
            return {
                "success": False,
                "error": "Neon AI Gateway is not provisioned on this Free plan branch (requires paid upgrade).",
                "status": self.get_status(),
            }
        if not tenant_id or not company_id:
            return {
                "success": False,
                "code": "MISSING_TENANT_CONTEXT",
                "error": "tenant_id and company_id are required to route Neon AI Gateway embeddings through llm_gateway.",
            }
        from core.ports.llm import DataPolicyViolationError, llm_gateway
        try:
            dc = llm_gateway.resolve_company_data_class(tenant_id, company_id)
            llm_gateway.enforce_data_class_firewall(
                tenant_id=tenant_id,
                company_id=company_id,
                provider="openai_compatible",
                model=model,
                data_class=dc,
            )
            llm_gateway.validate_endpoint_policy(self.base_url)
            return {
                "success": False,
                "code": "NOT_IMPLEMENTED",
                "error": "Neon AI Gateway direct embeddings HTTP bypassed llm_gateway; route embeddings via llm_gateway adapter before enabling.",
            }
        except DataPolicyViolationError as exc:
            return {"success": False, "code": "DATA_CLASS_POLICY_BLOCKED", "error": str(exc)}


# Singleton instance
neon_ai_gateway = NeonAIGatewayClient()
