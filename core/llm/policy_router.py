"""ZONATA Step 5 — Policy-Aware Model Router, Safe Fallback, Pinning & Second-Model Review.

Extends ``core/llm/`` (single model route). Invariants:
- Fallback NEVER weakens data-class or residency rules.
- Blocked/unhealthy/unverified free providers are never eligible for sensitive data.
- High-risk decisions require an independent second-model review from a DIFFERENT provider.
- Model versions are pinned and instantly rollback-able.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from core.security.data_flow_matrix import (
    DataClass,
    DataDestination,
    FlowAction,
    ProviderDataTerms,
    evaluate_data_flow,
)


@dataclass
class ModelRegistryEntry:
    provider: str
    model_id: str
    version: str
    deployment: str  # "local", "private", "hosted"
    modalities: List[str] = field(default_factory=lambda: ["text"])
    context_window: int = 8192
    supports_tools: bool = True
    supports_structured_output: bool = True
    region: str = "global"
    cost_per_1k_usd: float = 0.0
    available: bool = True
    blocked: bool = False
    benchmark_score: float = 0.0
    terms: Optional[ProviderDataTerms] = None
    rollback_version: Optional[str] = None

    def destination(self) -> DataDestination:
        if self.deployment == "local":
            return DataDestination.LOCAL_MODEL
        if self.deployment == "private":
            return DataDestination.PRIVATE_MODEL
        return DataDestination.HOSTED_MODEL


@dataclass(frozen=True)
class SecondModelReviewResult:
    primary_provider: str
    reviewer_provider: str
    independent: bool
    approved: bool
    reason: str


class SafeModelRouter:
    """Routes requests and fallbacks without ever weakening data rules."""

    def __init__(self, models: Optional[List[ModelRegistryEntry]] = None) -> None:
        self._models: Dict[str, ModelRegistryEntry] = {}
        for m in models or []:
            self.register(m)

    def register(self, entry: ModelRegistryEntry) -> None:
        self._models[entry.model_id] = entry

    def pin_and_upgrade(self, model_id: str, new_version: str) -> ModelRegistryEntry:
        entry = self._models[model_id]
        entry.rollback_version = entry.version
        entry.version = new_version
        return entry

    def rollback(self, model_id: str) -> ModelRegistryEntry:
        entry = self._models[model_id]
        if not entry.rollback_version:
            raise ValueError(f"No rollback_version recorded for '{model_id}'")
        entry.version, entry.rollback_version = entry.rollback_version, entry.version
        return entry

    def select_route(
        self,
        *,
        data_class: DataClass,
        required_region: Optional[str] = None,
        require_tools: bool = False,
        max_cost_per_1k_usd: Optional[float] = None,
        exclude_model_ids: Optional[set[str]] = None,
    ) -> Tuple[Optional[ModelRegistryEntry], List[str]]:
        excluded = exclude_model_ids or set()
        rejections: List[str] = []
        eligible: List[ModelRegistryEntry] = []

        for entry in self._models.values():
            if entry.model_id in excluded:
                rejections.append(f"{entry.model_id}: excluded")
                continue
            if entry.blocked:
                rejections.append(f"{entry.model_id}: blocked")
                continue
            if not entry.available:
                rejections.append(f"{entry.model_id}: unavailable")
                continue
            if require_tools and not entry.supports_tools:
                rejections.append(f"{entry.model_id}: no tools")
                continue
            if required_region and entry.region != required_region:
                rejections.append(f"{entry.model_id}: region mismatch ({entry.region} != {required_region})")
                continue
            if max_cost_per_1k_usd is not None and entry.cost_per_1k_usd > max_cost_per_1k_usd:
                rejections.append(f"{entry.model_id}: over budget")
                continue
            action, reason = evaluate_data_flow(data_class, entry.destination(), provider_terms=entry.terms)
            if action not in (FlowAction.ALLOW, FlowAction.REDACT):
                rejections.append(f"{entry.model_id}: {reason}")
                continue
            eligible.append(entry)

        if not eligible:
            return None, rejections
        # Rank highest benchmark, then lowest cost
        eligible.sort(key=lambda m: (-m.benchmark_score, m.cost_per_1k_usd))
        return eligible[0], rejections

    def select_independent_reviewer(
        self,
        *,
        primary_model_id: str,
        data_class: DataClass,
    ) -> SecondModelReviewResult:
        primary = self._models.get(primary_model_id)
        if not primary:
            return SecondModelReviewResult("", "", False, False, "Primary model not registered")
        for candidate in self._models.values():
            if candidate.provider == primary.provider:
                continue
            if candidate.blocked or not candidate.available:
                continue
            action, _ = evaluate_data_flow(data_class, candidate.destination(), provider_terms=candidate.terms)
            if action in (FlowAction.ALLOW, FlowAction.REDACT):
                return SecondModelReviewResult(
                    primary_provider=primary.provider,
                    reviewer_provider=candidate.provider,
                    independent=True,
                    approved=True,
                    reason=f"Independent reviewer selected: {candidate.model_id} ({candidate.provider})",
                )
        return SecondModelReviewResult(
            primary_provider=primary.provider,
            reviewer_provider="",
            independent=False,
            approved=False,
            reason="NO_INDEPENDENT_SAFE_REVIEWER",
        )
