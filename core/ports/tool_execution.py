"""ZONATA Sovereign Core — Tool Execution Port Contract (Step 1).

Every outbound tool invocation must traverse this contract (implemented by
ActionGateway / governed adapters). Unconfigured providers fail closed with
NOT_CONFIGURED / NOT_IMPLEMENTED — never silent success.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from core.ports.base import Port, PortStatus, ProviderResult


@dataclass
class ToolInvocationRequest:
    tenant_id: str
    actor_id: str
    tool_name: str
    operation: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""
    authority_grant_id: Optional[str] = None
    data_class: str = "internal"
    timeout_sec: float = 30.0


@dataclass
class ToolExecutionResult(ProviderResult):
    tool_name: str = ""
    operation: str = ""
    output: Dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""
    reconciled: bool = False


class ToolExecutionPort(Port):
    """Stable contract for governed tool execution."""

    name: str = "tool_execution"
    capability: str = "tool_execution"

    @abstractmethod
    def execute(self, request: ToolInvocationRequest) -> ToolExecutionResult:
        """Executes a governed tool call and returns an honest typed result."""


class NotConfiguredToolExecutionProvider(ToolExecutionPort):
    def __init__(self, reason: str = "No governed tool execution adapter configured"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def execute(self, request: ToolInvocationRequest) -> ToolExecutionResult:
        return ToolExecutionResult(
            status=PortStatus.NOT_CONFIGURED,
            provider=self.provider_name,
            tool_name=request.tool_name,
            operation=request.operation,
            idempotency_key=request.idempotency_key,
            error=self.reason,
        )
