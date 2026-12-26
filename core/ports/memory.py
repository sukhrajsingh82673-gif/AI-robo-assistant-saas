"""ZONATA Sovereign Core — Memory Port Contract (Step 1).

Permission-aware, tenant-scoped company memory contract keeping epistemic
states (fact, research, assumption, forecast, recommendation, decision,
action, outcome) distinct with source citations.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.ports.base import Port, PortStatus, ProviderResult


@dataclass
class MemoryRecord:
    record_id: str
    tenant_id: str
    layer: str
    owner_id: str
    data_class: str
    epistemic_state: str
    content: str
    source_ref: str
    version: int = 1
    verified: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MemoryQuery:
    tenant_id: str
    requester_id: str
    requester_role: str
    query: str
    layers: List[str] = field(default_factory=list)
    limit: int = 10


@dataclass
class MemorySearchResult(ProviderResult):
    records: List[MemoryRecord] = field(default_factory=list)
    citations: List[str] = field(default_factory=list)


class MemoryPort(Port):
    """Stable contract for tenant-scoped governed memory."""

    name: str = "memory"
    capability: str = "memory"

    @abstractmethod
    def write(self, record: MemoryRecord) -> ProviderResult:
        """Persists a memory record with tenant/source/epistemic metadata."""

    @abstractmethod
    def retrieve(self, query: MemoryQuery) -> MemorySearchResult:
        """Retrieves authorized memory records with source citations."""


class NotConfiguredMemoryProvider(MemoryPort):
    def __init__(self, reason: str = "Memory provider not configured"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def write(self, record: MemoryRecord) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def retrieve(self, query: MemoryQuery) -> MemorySearchResult:
        return MemorySearchResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)
