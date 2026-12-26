"""Step 5 tests: safe fallback preserving data rules, blocked provider, rollback & second-model review."""

from __future__ import annotations

from core.llm.policy_router import ModelRegistryEntry, SafeModelRouter
from core.security.data_flow_matrix import DataClass, ProviderDataTerms


def _build_router() -> SafeModelRouter:
    return SafeModelRouter([
        ModelRegistryEntry(
            provider="local_ollama", model_id="llama-local", version="v1",
            deployment="local", region="in-local", benchmark_score=0.80,
        ),
        ModelRegistryEntry(
            provider="openrouter_free", model_id="free-model", version="v1",
            deployment="hosted", region="us", benchmark_score=0.95,
            terms=ProviderDataTerms("openrouter_free", is_free_tier=True, trains_on_data=None, zero_retention=False, terms_url="https://x", verified=False),
        ),
        ModelRegistryEntry(
            provider="private_vpc", model_id="mistral-vpc", version="v1",
            deployment="private", region="eu", benchmark_score=0.85,
        ),
        ModelRegistryEntry(
            provider="blocked_vendor", model_id="evil-llm", version="v1",
            deployment="hosted", blocked=True, benchmark_score=0.99,
        ),
    ])


def test_restricted_data_fallback_never_leaks_to_free_or_blocked_provider() -> None:
    router = _build_router()
    # When local is up, CONFIDENTIAL_BUSINESS chooses private_vpc (higher benchmark) or local
    chosen, _ = router.select_route(data_class=DataClass.CONFIDENTIAL_BUSINESS)
    assert chosen is not None and chosen.model_id in ("mistral-vpc", "llama-local")

    # Force BOTH local and private down -> free hosted and blocked models MUST be rejected
    chosen2, reasons = router.select_route(
        data_class=DataClass.CONFIDENTIAL_BUSINESS,
        exclude_model_ids={"llama-local", "mistral-vpc"},
    )
    assert chosen2 is None
    joined = "\n".join(reasons)
    assert "evil-llm: blocked" in joined
    assert "free-model: DENY" in joined


def test_independent_second_model_review_and_version_rollback() -> None:
    router = _build_router()
    rev = router.select_independent_reviewer(
        primary_model_id="llama-local",
        data_class=DataClass.CONFIDENTIAL_BUSINESS,
    )
    assert rev.independent is True and rev.reviewer_provider == "private_vpc"

    # Pin upgrade + rollback
    router.pin_and_upgrade("llama-local", "v2")
    assert router._models["llama-local"].version == "v2"
    assert router._models["llama-local"].rollback_version == "v1"
    router.rollback("llama-local")
    assert router._models["llama-local"].version == "v1"
