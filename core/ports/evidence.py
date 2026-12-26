"""ZONATA Sovereign Core — Evidence Ledger Port Contract (Step 1).

Immutable append-only contract for request, policy decision, approval,
authorization, tool call, result, independent verification, and business
outcome evidence with Merkle chain verification.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from core.ports.base import Port, PortStatus, ProviderResult


@dataclass
class EvidenceEvent:
    tenant_id: str
    event_type: str
    actor_id: str
    subject_ref: str
    payload: Dict[str, Any] = field(default_factory=dict)
    parent_evidence_id: Optional[str] = None
    idempotency_key: str = ""


@dataclass
class EvidenceAppendResult(ProviderResult):
    sequence_id: Optional[int] = None
    merkle_hash: Optional[str] = None


class EvidencePort(Port):
    """Stable contract for tamper-evident append-only evidence ledgers."""

    name: str = "evidence"
    capability: str = "evidence"

    @abstractmethod
    def append(self, event: EvidenceEvent) -> EvidenceAppendResult:
        """Appends an immutable evidence record and returns its hash/ID."""

    @abstractmethod
    def verify_integrity(self, *, tenant_id: Optional[str] = None) -> ProviderResult:
        """Verifies chain/Merkle integrity honestly (never assumes valid)."""


class NotConfiguredEvidenceProvider(EvidencePort):
    def __init__(self, reason: str = "Evidence ledger provider not configured"):
        super().__init__(provider_name="not_configured", sandbox=False)
        self.reason = reason

    def probe(self) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def append(self, event: EvidenceEvent) -> EvidenceAppendResult:
        return EvidenceAppendResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)

    def verify_integrity(self, *, tenant_id: Optional[str] = None) -> ProviderResult:
        return ProviderResult(status=PortStatus.NOT_CONFIGURED, provider=self.provider_name, error=self.reason)
