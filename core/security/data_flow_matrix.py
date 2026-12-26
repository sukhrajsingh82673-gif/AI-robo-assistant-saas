"""ZONATA Step 3 — Six-Class Data Flow Policy Matrix & Provider Terms Registry.

Enforces flow rules across:
  Data classes: PUBLIC, INTERNAL, CONFIDENTIAL_BUSINESS, RESTRICTED_FINANCIAL, PII, CREDENTIALS
  Destinations: local_model, private_model, hosted_model, external_agent, tool_request, long_term_memory, export

Invariants:
- A free hosted model is NEVER assumed safe (denied for anything above PUBLIC unless
  verified non-training/zero-retention terms are explicitly recorded).
- CREDENTIALS never leave the vault to any model, external agent, memory, or export.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional, Tuple


class DataClass(str, Enum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL_BUSINESS = "CONFIDENTIAL_BUSINESS"
    RESTRICTED_FINANCIAL = "RESTRICTED_FINANCIAL"
    PII = "PII"
    CREDENTIALS = "CREDENTIALS"


class DataDestination(str, Enum):
    LOCAL_MODEL = "local_model"
    PRIVATE_MODEL = "private_model"
    HOSTED_MODEL = "hosted_model"
    EXTERNAL_AGENT = "external_agent"
    TOOL_REQUEST = "tool_request"
    LONG_TERM_MEMORY = "long_term_memory"
    EXPORT = "export"


class FlowAction(str, Enum):
    ALLOW = "ALLOW"
    REDACT = "REDACT"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


@dataclass(frozen=True)
class ProviderDataTerms:
    provider_id: str
    is_free_tier: bool
    trains_on_data: Optional[bool]  # None = UNKNOWN (treated as unsafe!)
    zero_retention: Optional[bool]
    terms_url: str
    verified: bool = False


# Strict default matrix: (DataClass, DataDestination) -> FlowAction
DATA_FLOW_MATRIX: Dict[Tuple[DataClass, DataDestination], FlowAction] = {
    # PUBLIC
    (DataClass.PUBLIC, DataDestination.LOCAL_MODEL): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.PRIVATE_MODEL): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.HOSTED_MODEL): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.EXTERNAL_AGENT): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.TOOL_REQUEST): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.LONG_TERM_MEMORY): FlowAction.ALLOW,
    (DataClass.PUBLIC, DataDestination.EXPORT): FlowAction.ALLOW,
    # INTERNAL
    (DataClass.INTERNAL, DataDestination.LOCAL_MODEL): FlowAction.ALLOW,
    (DataClass.INTERNAL, DataDestination.PRIVATE_MODEL): FlowAction.ALLOW,
    (DataClass.INTERNAL, DataDestination.HOSTED_MODEL): FlowAction.ALLOW,
    (DataClass.INTERNAL, DataDestination.EXTERNAL_AGENT): FlowAction.REQUIRE_APPROVAL,
    (DataClass.INTERNAL, DataDestination.TOOL_REQUEST): FlowAction.ALLOW,
    (DataClass.INTERNAL, DataDestination.LONG_TERM_MEMORY): FlowAction.ALLOW,
    (DataClass.INTERNAL, DataDestination.EXPORT): FlowAction.REQUIRE_APPROVAL,
    # CONFIDENTIAL_BUSINESS
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.LOCAL_MODEL): FlowAction.ALLOW,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.PRIVATE_MODEL): FlowAction.ALLOW,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.HOSTED_MODEL): FlowAction.DENY,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.EXTERNAL_AGENT): FlowAction.DENY,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.TOOL_REQUEST): FlowAction.REQUIRE_APPROVAL,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.LONG_TERM_MEMORY): FlowAction.ALLOW,
    (DataClass.CONFIDENTIAL_BUSINESS, DataDestination.EXPORT): FlowAction.REQUIRE_APPROVAL,
    # RESTRICTED_FINANCIAL
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.LOCAL_MODEL): FlowAction.ALLOW,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.PRIVATE_MODEL): FlowAction.REQUIRE_APPROVAL,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.HOSTED_MODEL): FlowAction.DENY,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.EXTERNAL_AGENT): FlowAction.DENY,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.TOOL_REQUEST): FlowAction.REQUIRE_APPROVAL,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.LONG_TERM_MEMORY): FlowAction.REQUIRE_APPROVAL,
    (DataClass.RESTRICTED_FINANCIAL, DataDestination.EXPORT): FlowAction.REQUIRE_APPROVAL,
    # PII
    (DataClass.PII, DataDestination.LOCAL_MODEL): FlowAction.REDACT,
    (DataClass.PII, DataDestination.PRIVATE_MODEL): FlowAction.REDACT,
    (DataClass.PII, DataDestination.HOSTED_MODEL): FlowAction.DENY,
    (DataClass.PII, DataDestination.EXTERNAL_AGENT): FlowAction.DENY,
    (DataClass.PII, DataDestination.TOOL_REQUEST): FlowAction.REDACT,
    (DataClass.PII, DataDestination.LONG_TERM_MEMORY): FlowAction.REDACT,
    (DataClass.PII, DataDestination.EXPORT): FlowAction.REQUIRE_APPROVAL,
    # CREDENTIALS (never leave vault!)
    (DataClass.CREDENTIALS, DataDestination.LOCAL_MODEL): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.PRIVATE_MODEL): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.HOSTED_MODEL): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.EXTERNAL_AGENT): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.TOOL_REQUEST): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.LONG_TERM_MEMORY): FlowAction.DENY,
    (DataClass.CREDENTIALS, DataDestination.EXPORT): FlowAction.DENY,
}


def evaluate_data_flow(
    data_class: DataClass,
    destination: DataDestination,
    *,
    provider_terms: Optional[ProviderDataTerms] = None,
) -> Tuple[FlowAction, str]:
    """Evaluates whether ``data_class`` may flow to ``destination`` (fail-closed)."""
    base = DATA_FLOW_MATRIX.get((data_class, destination), FlowAction.DENY)

    # Free / unverified hosted models are NEVER assumed safe for non-PUBLIC data
    if destination == DataDestination.HOSTED_MODEL and data_class != DataClass.PUBLIC:
        if provider_terms is None:
            return FlowAction.DENY, f"DENY: no recorded data terms for hosted model ({data_class.value})"
        if provider_terms.is_free_tier and not (provider_terms.verified and provider_terms.trains_on_data is False):
            return FlowAction.DENY, f"DENY: free hosted model '{provider_terms.provider_id}' is not verified non-training"
        if provider_terms.trains_on_data is not False or provider_terms.zero_retention is not True:
            return FlowAction.DENY, f"DENY: hosted model '{provider_terms.provider_id}' lacks verified zero-retention/no-train terms"

    return base, f"{base.value}: ({data_class.value} -> {destination.value})"
