"""ZONATA Step 3 — Incident Response Engine (Detect, Contain, Investigate, Recover).

Supports all 9 required incident classes and guarantees that suspending ONE
rogue agent never stops the rest of the company. Preserves tenant-scoped
forensic evidence records.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix

INCIDENT_CLASSES = frozenset({
    "credential_theft",
    "rogue_agent",
    "cross_tenant_attempt",
    "exfiltration",
    "malicious_code",
    "provider_compromise",
    "model_misuse",
    "unauthorized_money_action",
    "resource_abuse",
})


@dataclass
class IncidentRecord:
    incident_id: str
    tenant_id: str
    incident_class: str
    severity: str
    target_id: str
    state: str  # DETECTED, CONTAINED, INVESTIGATING, RECOVERED
    summary: str
    forensic_evidence: List[Dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    contained_switch_id: Optional[str] = None


class IncidentResponseEngine:
    """Tenant-scoped incident lifecycle engine with single-agent containment."""

    def __init__(self) -> None:
        self._incidents: Dict[str, IncidentRecord] = {}

    def detect(
        self,
        *,
        tenant_id: str,
        incident_class: str,
        severity: str,
        target_id: str,
        summary: str,
        evidence: Optional[Dict[str, Any]] = None,
    ) -> IncidentRecord:
        if incident_class not in INCIDENT_CLASSES:
            raise ValueError(f"Unsupported incident_class '{incident_class}'")
        rec = IncidentRecord(
            incident_id=f"inc_{secrets.token_hex(8)}",
            tenant_id=tenant_id,
            incident_class=incident_class,
            severity=severity.upper(),
            target_id=target_id,
            state="DETECTED",
            summary=summary,
            forensic_evidence=[{"phase": "DETECT", "at": time.time(), "data": dict(evidence or {})}],
        )
        self._incidents[rec.incident_id] = rec
        return rec

    def contain_single_agent(
        self,
        incident_id: str,
        *,
        tenant_id: str,
        actor_id: str = "HUMAN_OWNER",
    ) -> IncidentRecord:
        """Suspends ONLY the affected agent without stopping the tenant/company."""
        rec = self._get_tenant_incident(incident_id, tenant_id)
        ks = KillSwitchMatrix(tenant_id=tenant_id)
        switch_id = ks.activate(
            KillSwitchLevel.AGENT,
            rec.target_id,
            f"Incident {incident_id}: {rec.incident_class}",
            activated_by=actor_id,
        )
        rec.state = "CONTAINED"
        rec.contained_switch_id = switch_id
        rec.forensic_evidence.append({
            "phase": "CONTAIN",
            "at": time.time(),
            "scope": KillSwitchLevel.AGENT,
            "target_id": rec.target_id,
            "switch_id": switch_id,
            "actor_id": actor_id,
        })
        return rec

    def investigate(self, incident_id: str, *, tenant_id: str, findings: Dict[str, Any]) -> IncidentRecord:
        rec = self._get_tenant_incident(incident_id, tenant_id)
        rec.state = "INVESTIGATING"
        rec.forensic_evidence.append({"phase": "INVESTIGATE", "at": time.time(), "findings": dict(findings)})
        return rec

    def recover(self, incident_id: str, *, tenant_id: str, actor_id: str = "HUMAN_OWNER", resolution: str) -> IncidentRecord:
        rec = self._get_tenant_incident(incident_id, tenant_id)
        if rec.contained_switch_id:
            ks = KillSwitchMatrix(tenant_id=tenant_id)
            ks.deactivate(rec.contained_switch_id, deactivated_by=actor_id)
        rec.state = "RECOVERED"
        rec.forensic_evidence.append({"phase": "RECOVER", "at": time.time(), "actor_id": actor_id, "resolution": resolution})
        return rec

    def _get_tenant_incident(self, incident_id: str, tenant_id: str) -> IncidentRecord:
        rec = self._incidents.get(incident_id)
        if not rec or rec.tenant_id != tenant_id:
            raise KeyError(f"Incident '{incident_id}' not found for tenant '{tenant_id}'")
        return rec
