"""ZONATA Sovereign Core — Integration Connector Port Contract (Step 1).

Replaces empty ``{}`` live connector stubs with typed contracts requiring
idempotency keys, tenant scope, and explicit NOT_CONFIGURED / NOT_IMPLEMENTED
responses when unconfigured or unbuilt.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict

from core.ports.base import Port, PortStatus, ProviderResult


@dataclass
class IntegrationCallRequest:
    tenant_id: str
    connector_id: str
    operation: str
    payload: Dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""
    credential_ref: str = ""
    data_class: str = "internal"


@dataclass
class IntegrationCallResult(ProviderResult):
    connector_id: str = ""
    operation: str = ""
    response: Dict[str, Any] = field(default_factory=dict)
    external_id: str = ""


class IntegrationPort(Port):
    """Stable contract for external connectors (REST, GraphQL, MCP, A2A, webhooks)."""

    name: str = "integration"
    capability: str = "integration"

    @abstractmethod
    def invoke(self, request: IntegrationCallRequest) -> IntegrationCallResult:
        """Invokes a connector operation and returns an honest typed result."""


class NotImplementedIntegrationProvider(IntegrationPort):
    def __init__(self, connector_id: str = "unknown", reason: str = "Connector live mode is NOT_IMPLEMENTED"):
        super().__init__(provider_name=connector_id, sandbox=False)
        self.connector_id = connector_id
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_IMPLEMENTED, provider=self.provider_name, error=self.reason)

    def invoke(self, request: IntegrationCallRequest) -> IntegrationCallResult:
        return IntegrationCallResult(
            status=PortStatus.NOT_IMPLEMENTED,
            provider=self.provider_name,
            connector_id=request.connector_id,
            operation=request.operation,
            error=self.reason,
        )
