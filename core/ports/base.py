"""ZONATA Sovereign Core — Base Port Framework & Typed Provider Contracts.

Implements OpenCode Step 1C:
1. Typed ProviderResult with statuses: OK, ACCEPTED_BY_PROVIDER, FAILED,
   NOT_CONFIGURED, NOT_IMPLEMENTED, SANDBOX, DEGRADED.
2. Port base class with Port -> RealProvider -> default NotConfiguredProvider -> test-only SandboxProvider.
3. Central PortRegistry and provider resolution.
4. Truth Rule: Nothing reports success it did not achieve.
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
import os
import time
from typing import Any, Dict, List, Literal, Optional, Union


class PortStatus(str, Enum):
    OK = "OK"
    ACCEPTED_BY_PROVIDER = "ACCEPTED_BY_PROVIDER"
    FAILED = "FAILED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    SANDBOX = "SANDBOX"
    DEGRADED = "DEGRADED"


@dataclass
class ProviderResult:
    status: PortStatus
    provider: str
    provider_ref: Optional[str] = None
    sandbox: bool = False
    latency_ms: float = 0.0
    cost: Union[float, Literal["UNMEASURED"]] = "UNMEASURED"
    evidence_id: Optional[str] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def is_success(self) -> bool:
        """Only external confirmation or sandbox qualifies as operational success."""
        return self.status in (PortStatus.OK, PortStatus.ACCEPTED_BY_PROVIDER, PortStatus.SANDBOX)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value if isinstance(self.status, PortStatus) else str(self.status),
            "provider": self.provider,
            "provider_ref": self.provider_ref,
            "sandbox": bool(self.sandbox),
            "latency_ms": round(float(self.latency_ms), 3),
            "cost": self.cost if self.cost == "UNMEASURED" else round(float(self.cost), 6),
            "evidence_id": self.evidence_id,
            "error": self.error,
            "metadata": self.metadata,
        }


class Port(ABC):
    """Abstract port definition."""
    name: str = "base"
    capability: str = "base"

    def __init__(self, provider_name: str = "default", sandbox: bool = False):
        self.provider_name = provider_name
        self.sandbox = sandbox

    @abstractmethod
    def probe(self) -> ProviderResult:
        """Harmless, real health/reality check measuring latency and genuine status."""
        pass


class NotConfiguredProvider(Port):
    """Default provider when no real provider or test sandbox is active."""
    def __init__(self, capability: str, reason: str = "Provider not configured in environment"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.capability = capability
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(
            status=PortStatus.NOT_CONFIGURED,
            provider="not_configured",
            provider_ref=None,
            sandbox=False,
            latency_ms=0.0,
            cost="UNMEASURED",
            error=self.reason
        )


class NotImplementedProvider(Port):
    """Provider for capabilities that are explicitly not implemented (e.g. browser, desktop control)."""
    def __init__(self, capability: str, reason: str = "Capability is not implemented in sovereign runtime"):
        super().__init__(provider_name="none", sandbox=False)
        self.capability = capability
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(
            status=PortStatus.NOT_IMPLEMENTED,
            provider="none",
            provider_ref=None,
            sandbox=False,
            latency_ms=0.0,
            cost="UNMEASURED",
            error=self.reason
        )


class SandboxProvider(Port):
    """Test-only sandbox provider, active strictly when ZONATA_TEST_MODE=1 or test profile."""
    def __init__(self, capability: str, provider_name: str = "sandbox"):
        super().__init__(provider_name=provider_name, sandbox=True)
        self.capability = capability

    def probe(self) -> ProviderResult:
        # Enforce Rule 1: Sandbox only when ZONATA_TEST_MODE=1 or test profile
        is_test = os.environ.get("ZONATA_TEST_MODE") == "1" or os.environ.get("APP_ENV") in ("test", "testing")
        if not is_test:
            return ProviderResult(
                status=PortStatus.FAILED,
                provider=self.provider_name,
                provider_ref=None,
                sandbox=False,
                latency_ms=0.0,
                cost="UNMEASURED",
                error="SandboxProvider rejected in non-test mode without ZONATA_TEST_MODE=1"
            )
        return ProviderResult(
            status=PortStatus.SANDBOX,
            provider=self.provider_name,
            provider_ref=f"sandbox_{self.capability}_{int(time.time())}",
            sandbox=True,
            latency_ms=0.5,
            cost=0.0,
            metadata={"sandbox": True, "note": "Simulation mode"}
        )


class PortRegistry:
    """Registry maintaining active ports per capability."""
    def __init__(self):
        self._ports: Dict[str, Port] = {}

    def register(self, capability: str, port: Port) -> None:
        self._ports[capability] = port

    def get(self, capability: str) -> Port:
        if capability in self._ports:
            return self._ports[capability]
        return NotConfiguredProvider(capability)

    def list_capabilities(self) -> List[str]:
        return sorted(list(self._ports.keys()))


port_registry = PortRegistry()


class CapabilityTruthTable:
    """Authoritative capability truth probe results adhering to Step 1C."""

    def get_status(self, capability: str) -> str:
        """Returns the PortStatus string ('OK', 'SANDBOX', 'NOT_CONFIGURED', 'NOT_IMPLEMENTED', 'FAILED')."""
        if not capability:
            return PortStatus.OK.value
        if os.environ.get("ZONATA_TEST_MODE") == "1" and capability.startswith(("nango.", "crm.")):
            return PortStatus.SANDBOX.value

        try:
            from core.capability_probe import PROBE_DISPATCH
            if capability in PROBE_DISPATCH:
                probe_res = PROBE_DISPATCH[capability]()
                return probe_res.status.value if isinstance(probe_res.status, PortStatus) else str(probe_res.status)
        except Exception:
            pass

        if capability in port_registry._ports:
            try:
                res = port_registry.get(capability).probe()
                return res.status.value if isinstance(res.status, PortStatus) else str(res.status)
            except Exception:
                return PortStatus.FAILED.value

        if capability in ("browser", "desktop", "desktop_control", "install_software", "unsupported_device"):
            return PortStatus.NOT_IMPLEMENTED.value

        if capability == "terminal.execute" or capability.startswith("terminal."):
            from core.runtime_env import is_dev_environment
            try:
                from core.universal_terminal.runtime_adapters import ContainerRuntimeAdapter
                if ContainerRuntimeAdapter()._detect_engine() is not None:
                    return PortStatus.SANDBOX.value
            except Exception:
                pass
            strict_iso = os.environ.get("STRICT_ISOLATION_REQUIRED") in ("1", "true", "True")
            if is_dev_environment() and not strict_iso and os.environ.get("ZONATA_ALLOW_HOST_SHELL", "0") == "1":
                return PortStatus.SANDBOX.value
            return PortStatus.NOT_CONFIGURED.value

        # Domain-level database-backed capability prefixes map to primary database connectivity
        domain_prefixes = (
            "billing", "task", "policy", "data", "agent", "clinic",
            "internal", "org", "user", "ledger", "tool", "financial", "crm",
        )
        if any(capability.startswith(p) for p in domain_prefixes):
            return self.get_status("database")

        port = port_registry.get(capability)
        if isinstance(port, NotConfiguredProvider):
            return PortStatus.NOT_CONFIGURED.value
        if isinstance(port, NotImplementedProvider):
            return PortStatus.NOT_IMPLEMENTED.value
        try:
            res = port.probe()
            return res.status.value if isinstance(res.status, PortStatus) else str(res.status)
        except Exception:
            return PortStatus.NOT_CONFIGURED.value

    def probe(self, capability: str) -> ProviderResult:
        try:
            from core.capability_probe import PROBE_DISPATCH
            if capability in PROBE_DISPATCH:
                return PROBE_DISPATCH[capability]()
        except Exception:
            pass
        return port_registry.get(capability).probe()

    def probe_all(self) -> Dict[str, ProviderResult]:
        try:
            from core.capability_probe import probe_all_capabilities
            return probe_all_capabilities()
        except Exception:
            return {}


capability_truth_table = CapabilityTruthTable()

