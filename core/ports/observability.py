"""ZONATA Sovereign Core — Observability Port Contract (Step 1).

Tenant-scoped structured metrics, logs, traces, and alerts independent of AI
runtime availability.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, Dict, Optional

from core.ports.base import Port, PortStatus, ProviderResult


class ObservabilityPort(Port):
    """Stable contract for telemetry, metrics, traces, and structured audit events."""

    name: str = "observability"
    capability: str = "observability"

    @abstractmethod
    def emit_metric(
        self,
        metric_name: str,
        value: float,
        *,
        tenant_id: str,
        labels: Optional[Dict[str, str]] = None,
    ) -> ProviderResult:
        """Records a tenant-scoped numeric metric."""

    @abstractmethod
    def emit_event(
        self,
        event_name: str,
        payload: Dict[str, Any],
        *,
        tenant_id: str,
        severity: str = "info",
    ) -> ProviderResult:
        """Records a tenant-scoped structured event (no secrets allowed)."""


class NotConfiguredObservabilityProvider(ObservabilityPort):
    def __init__(self, reason: str = "Observability provider not configured"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def emit_metric(
        self,
        metric_name: str,
        value: float,
        *,
        tenant_id: str,
        labels: Optional[Dict[str, str]] = None,
    ) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def emit_event(
        self,
        event_name: str,
        payload: Dict[str, Any],
        *,
        tenant_id: str,
        severity: str = "info",
    ) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)
