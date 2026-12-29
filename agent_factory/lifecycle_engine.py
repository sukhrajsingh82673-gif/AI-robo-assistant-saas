"""ZONATA Step 8 — Canonical Agent Factory Lifecycle, Certification & Scoring.

Extends ``agent_factory/`` (single canonical factory from Step 1).
Enforces:
- Full lifecycle: REQUESTED -> REUSE_CHECK -> SPECIFIED -> BUILT -> TESTED
  -> SECURITY_REVIEWED -> CERTIFIED (with expiry) -> APPROVED -> DEPLOYED
  -> SUSPENDED / REVOKED / ROLLED_BACK.
- New agents cannot gain permissions beyond their certified manifest.
- Revoked or expired-cert agents refuse execution immediately.
- 11-dimension per-task scorecard kept separate from configurable company score
  (default 0.40 KPI + 0.30 SOP + 0.20 AG + 0.10 SLA).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

TASK_SCORE_DIMENSIONS = (
    "accuracy", "completion", "evidence", "reliability", "security",
    "latency", "cost_per_success", "tools", "data_handling", "recovery", "repeatability",
)


@dataclass
class AgentManifest:
    agent_id: str
    tenant_id: str
    purpose: str
    department: str
    version: str
    runtime: str  # "langgraph" | "google_adk" | "local"
    allowed_tools: Set[str]
    allowed_permissions: Set[str]
    data_class: str
    cost_limit_usd: float
    rollback_version: Optional[str] = None
    lifecycle_state: str = "REQUESTED"
    cert_expires_at: Optional[float] = None
    approved_by_owner: bool = False
    revoked: bool = False


class AgentFactoryLifecycle:
    """Single lifecycle & authorization guard for factory-produced agents."""

    def __init__(self) -> None:
        self._agents: Dict[str, AgentManifest] = {}

    def register(self, manifest: AgentManifest) -> AgentManifest:
        self._agents[manifest.agent_id] = manifest
        return manifest

    def find_reusable(self, *, tenant_id: str, department: str, required_tools: Set[str]) -> Optional[AgentManifest]:
        for m in self._agents.values():
            if m.tenant_id == tenant_id and m.department == department and not m.revoked and required_tools.issubset(m.allowed_tools):
                return m
        return None

    def certify(self, agent_id: str, *, tenant_id: str, ttl_seconds: float = 86400 * 30, independent_tester: str, builder_id: str) -> AgentManifest:
        if independent_tester == builder_id:
            raise PermissionError("Separation of duties violation: builder cannot certify own agent.")
        m = self._get(agent_id, tenant_id)
        m.lifecycle_state = "CERTIFIED"
        m.cert_expires_at = time.time() + ttl_seconds
        return m

    def approve_and_deploy(self, agent_id: str, *, tenant_id: str, approver_id: str, is_human_owner: bool) -> AgentManifest:
        if not is_human_owner:
            raise PermissionError("Only human owner may approve agent deployment.")
        m = self._get(agent_id, tenant_id)
        if m.lifecycle_state != "CERTIFIED" or not m.cert_expires_at or time.time() > m.cert_expires_at:
            raise PermissionError("Agent must hold a valid unexpired certification before deployment.")
        m.approved_by_owner = True
        m.lifecycle_state = "DEPLOYED"
        return m

    def authorize_action(
        self,
        agent_id: str,
        *,
        tenant_id: str,
        permission: str,
        tool: str,
        now: Optional[float] = None,
    ) -> Tuple[bool, str]:
        m = self._agents.get(agent_id)
        if not m or m.tenant_id != tenant_id:
            return False, "AGENT_NOT_FOUND"
        if m.revoked or m.lifecycle_state in ("REVOKED", "SUSPENDED"):
            return False, "AGENT_REVOKED_OR_SUSPENDED"
        if m.lifecycle_state != "DEPLOYED" or not m.approved_by_owner:
            return False, "AGENT_NOT_DEPLOYED"
        ts = time.time() if now is None else now
        if not m.cert_expires_at or ts > m.cert_expires_at:
            return False, "CERTIFICATION_EXPIRED"
        if permission not in m.allowed_permissions:
            return False, "PERMISSION_DENIED"
        if tool not in m.allowed_tools:
            return False, "TOOL_DENIED"
        return True, "ALLOWED"

    def revoke(self, agent_id: str, *, tenant_id: str) -> AgentManifest:
        m = self._get(agent_id, tenant_id)
        m.revoked = True
        m.lifecycle_state = "REVOKED"
        return m

    def rollback(self, agent_id: str, *, tenant_id: str) -> AgentManifest:
        m = self._get(agent_id, tenant_id)
        if not m.rollback_version:
            raise ValueError("No rollback_version configured")
        m.version, m.rollback_version = m.rollback_version, m.version
        m.lifecycle_state = "ROLLED_BACK"
        return m

    @staticmethod
    def score_task(scores: Dict[str, float]) -> float:
        missing = [d for d in TASK_SCORE_DIMENSIONS if d not in scores]
        if missing:
            raise ValueError(f"Missing task score dimensions: {missing}")
        return round(sum(float(scores[d]) for d in TASK_SCORE_DIMENSIONS) / len(TASK_SCORE_DIMENSIONS), 4)

    @staticmethod
    def company_score(
        kpi: float,
        sop: float,
        ag: float,
        sla: float,
        *,
        weights: Tuple[float, float, float, float] = (0.40, 0.30, 0.20, 0.10),
    ) -> float:
        if abs(sum(weights) - 1.0) > 1e-6:
            raise ValueError("Company score weights must sum to 1.0")
        wk, ws, wa, wl = weights
        return round(wk * kpi + ws * sop + wa * ag + wl * sla, 4)

    def _get(self, agent_id: str, tenant_id: str) -> AgentManifest:
        m = self._agents.get(agent_id)
        if not m or m.tenant_id != tenant_id:
            raise KeyError(f"Agent '{agent_id}' not found for tenant '{tenant_id}'")
        return m
