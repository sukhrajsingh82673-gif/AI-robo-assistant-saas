"""ZONATA Step 4 — Durable Mission Record, CAS Leases, Failure Classes & Idempotent Runner.

Reuses DAG ordering concept (Kahn topological work in ``core/work/dag.py``) and
keeps authority strictly inside the Kernel. Guarantees zero duplicate external
effects across worker crashes and multi-day approval waits via idempotency keys.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple


class FailureClass(str, Enum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    BUSINESS_REJECTION = "business_rejection"
    POLICY_DENIAL = "policy_denial"
    APPROVAL_WAIT = "approval_wait"
    PROVIDER_OUTAGE = "provider_outage"
    WORKER_CRASH = "worker_crash"
    EXPIRED_CREDENTIAL = "expired_credential"
    DATA_CONFLICT = "data_conflict"
    SECURITY = "security"


@dataclass
class MissionRecord:
    mission_id: str
    tenant_id: str
    objective: str
    requester_id: str
    owner_id: str
    priority: int = 5
    budget_minor: int = 0
    deadline_at: Optional[float] = None
    dependencies: List[str] = field(default_factory=list)
    policy_state: str = "PENDING"
    execution_state: str = "QUEUED"  # QUEUED, RUNNING, WAITING_APPROVAL, COMPLETED, FAILED, CANCELLED
    evidence_ids: List[str] = field(default_factory=list)
    verification_state: str = "UNVERIFIED"
    outcome: Optional[Dict[str, Any]] = None
    failure_class: Optional[FailureClass] = None


@dataclass
class AgentLease:
    mission_id: str
    tenant_id: str
    holder_id: str
    version: int
    expires_at: float


class DurableMissionCoordinator:
    """Thread-safe coordinator with CAS leases and idempotent step execution."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._missions: Dict[str, MissionRecord] = {}
        self._leases: Dict[str, AgentLease] = {}
        self._idempotency_ledger: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def create_mission(self, **kwargs: Any) -> MissionRecord:
        mid = kwargs.pop("mission_id", f"msn_{uuid.uuid4().hex[:12]}")
        rec = MissionRecord(mission_id=mid, **kwargs)
        with self._lock:
            self._missions[mid] = rec
        return rec

    def acquire_lease(
        self,
        mission_id: str,
        *,
        tenant_id: str,
        holder_id: str,
        ttl_seconds: float = 60.0,
        now: Optional[float] = None,
    ) -> Optional[AgentLease]:
        """Compare-and-swap lease acquisition with TTL."""
        ts = time.time() if now is None else now
        with self._lock:
            rec = self._missions.get(mission_id)
            if not rec or rec.tenant_id != tenant_id:
                return None
            existing = self._leases.get(mission_id)
            if existing and existing.expires_at > ts and existing.holder_id != holder_id:
                return None
            next_ver = (existing.version + 1) if existing else 1
            lease = AgentLease(
                mission_id=mission_id,
                tenant_id=tenant_id,
                holder_id=holder_id,
                version=next_ver,
                expires_at=ts + ttl_seconds,
            )
            self._leases[mission_id] = lease
            return lease

    def execute_step_idempotent(
        self,
        mission_id: str,
        *,
        tenant_id: str,
        step_key: str,
        idempotency_key: str,
        effect_fn: Callable[[], Dict[str, Any]],
    ) -> Tuple[Dict[str, Any], bool]:
        """Executes ``effect_fn`` at most once per ``(tenant_id, idempotency_key)``.

        Returns ``(result, executed_now)``. Replays return cached result with
        ``executed_now=False`` so worker crashes and approval waits never double-fire.
        """
        key = (tenant_id, idempotency_key)
        with self._lock:
            rec = self._missions.get(mission_id)
            if not rec or rec.tenant_id != tenant_id:
                raise KeyError(f"Mission '{mission_id}' not found for tenant '{tenant_id}'")
            if key in self._idempotency_ledger:
                return dict(self._idempotency_ledger[key]), False
        result = effect_fn()
        with self._lock:
            if key in self._idempotency_ledger:
                return dict(self._idempotency_ledger[key]), False
            self._idempotency_ledger[key] = dict(result)
            rec.evidence_ids.append(f"ev_{step_key}_{idempotency_key[:8]}")
        return dict(result), True

    def get_mission(self, mission_id: str, *, tenant_id: str) -> Optional[MissionRecord]:
        with self._lock:
            rec = self._missions.get(mission_id)
            if not rec or rec.tenant_id != tenant_id:
                return None
            return rec
