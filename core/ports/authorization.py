"""ZONATA Sovereign Core — Authorization Port Contract (Step 1).

Canonical policy & authorization decision contract covering ALLOW, DENY,
REQUIRE_APPROVAL, REDACT, SANDBOX_ONLY, and ESCALATE.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from core.ports.base import Port, PortStatus, ProviderResult


class AuthDecision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    REDACT = "REDACT"
    SANDBOX_ONLY = "SANDBOX_ONLY"
    ESCALATE = "ESCALATE"


@dataclass
class AuthorizationRequest:
    tenant_id: str
    identity_id: str
    role: str
    capability: str
    target: str
    data_class: str = "internal"
    money_exposure_minor: int = 0
    risk_level: str = "low"
    environment: str = "local"
    context: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AuthorizationResult(ProviderResult):
    decision: AuthDecision = AuthDecision.DENY
    reasons: List[str] = field(default_factory=list)
    required_approvals: List[str] = field(default_factory=list)
    grant_id: Optional[str] = None


class AuthorizationPort(Port):
    """Stable contract for policy evaluation and authorization grants."""

    name: str = "authorization"
    capability: str = "authorization"

    @abstractmethod
    def evaluate(self, request: AuthorizationRequest) -> AuthorizationResult:
        """Evaluates an authorization request; must fail closed (DENY) on error."""


class FailClosedAuthorizationProvider(AuthorizationPort):
    def __init__(self, reason: str = "Authorization provider not configured"):
        super().__init__(provider_name="fail_closed", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def evaluate(self, request: AuthorizationRequest) -> AuthorizationResult:
        return AuthorizationResult(
            status=PortStatus.NOT_CONFIGURED,
            provider=self.provider_name,
            decision=AuthDecision.DENY,
            reasons=[self.reason],
            error=self.reason,
        )
