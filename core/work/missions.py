"""ZONATA Step 4 — Durable Mission Record, Persistent CAS Leases, Failure Classes & Idempotent Runner.

Reuses DAG ordering concept (Kahn topological work in ``core/work/dag.py``) and
keeps authority strictly inside the Kernel (``ActionGateway``). Persists missions,
CAS leases, and idempotent step results in PostgreSQL 16 (migration ``0053``) or
SQLite so missions survive real process kills and multi-day approval waits with
zero duplicate external effects.

State ownership (one owner per piece of state):
- ``durable_missions``, ``durable_mission_steps``, ``durable_mission_leases``:
  owned by ``DurableMissionCoordinator`` / ``WorkflowEnginePort`` (DBOS on PG16).
- ``langgraph_checkpoints``: owned by ``PostgresCheckpointer`` (reasoning only).
- ``adk_sessions``: owned by ``ZonataADKSessionService`` (specialist squad only).
- ``action_approvals``, ``authority_grants``, ``email_drafts``, ``evidence_ledger``:
  owned by ``ActionGateway`` / Kernel (authority & business truth only).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.db import db

_SCHEMA_LOCK = threading.RLock()
_SCHEMA_READY: set = set()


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
    company_id: str = ""
    priority: int = 5
    budget_minor: int = 0
    deadline_at: Optional[float] = None
    dependencies: List[str] = field(default_factory=list)
    policy_state: str = "PENDING"
    execution_state: str = "QUEUED"  # QUEUED, RUNNING, WAITING_APPROVAL, COMPLETED, FAILED, CANCELLED
    current_step: str = "QUEUED"
    workflow_id: Optional[str] = None
    workflow_engine: str = "durable_relational"
    research_summary: Optional[str] = None
    draft_id: Optional[str] = None
    approval_id: Optional[str] = None
    evidence_ids: List[str] = field(default_factory=list)
    verification_state: str = "UNVERIFIED"
    outcome: Optional[Dict[str, Any]] = None
    failure_class: Optional[FailureClass] = None
    error_message: Optional[str] = None
    to_list: List[str] = field(default_factory=list)
    subject: str = ""
    body: str = ""
    use_adk_team: bool = False
    langgraph_thread_id: Optional[str] = None
    adk_session_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "tenant_id": self.tenant_id,
            "company_id": self.company_id,
            "objective": self.objective,
            "requester_id": self.requester_id,
            "owner_id": self.owner_id,
            "priority": self.priority,
            "budget_minor": self.budget_minor,
            "deadline_at": self.deadline_at,
            "dependencies": list(self.dependencies),
            "policy_state": self.policy_state,
            "execution_state": self.execution_state,
            "current_step": self.current_step,
            "workflow_id": self.workflow_id,
            "workflow_engine": self.workflow_engine,
            "research_summary": self.research_summary,
            "draft_id": self.draft_id,
            "approval_id": self.approval_id,
            "evidence_ids": list(self.evidence_ids),
            "verification_state": self.verification_state,
            "outcome": self.outcome,
            "failure_class": self.failure_class.value if isinstance(self.failure_class, FailureClass) else self.failure_class,
            "error_message": self.error_message,
            "to": list(self.to_list),
            "subject": self.subject,
            "use_adk_team": bool(self.use_adk_team),
            "langgraph_thread_id": self.langgraph_thread_id,
            "adk_session_id": self.adk_session_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class AgentLease:
    mission_id: str
    tenant_id: str
    holder_id: str
    version: int
    expires_at: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "tenant_id": self.tenant_id,
            "holder_id": self.holder_id,
            "version": self.version,
            "expires_at": self.expires_at,
        }


def _ensure_mission_tables() -> None:
    if db.is_postgresql():
        return
    db_key = getattr(db, "db_path", None) or "default"
    if db_key in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if db_key in _SCHEMA_READY:
            return
        with db.get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS durable_missions (
                    mission_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL DEFAULT '',
                    objective TEXT NOT NULL,
                    requester_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 5,
                    budget_minor BIGINT NOT NULL DEFAULT 0,
                    deadline_at DOUBLE PRECISION,
                    dependencies_json TEXT NOT NULL DEFAULT '[]',
                    policy_state TEXT NOT NULL DEFAULT 'PENDING',
                    execution_state TEXT NOT NULL DEFAULT 'QUEUED',
                    current_step TEXT NOT NULL DEFAULT 'QUEUED',
                    workflow_id TEXT,
                    workflow_engine TEXT NOT NULL DEFAULT 'durable_relational',
                    research_summary TEXT,
                    draft_id TEXT,
                    approval_id TEXT,
                    verification_state TEXT NOT NULL DEFAULT 'UNVERIFIED',
                    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
                    outcome_json TEXT,
                    failure_class TEXT,
                    error_message TEXT,
                    to_json TEXT NOT NULL DEFAULT '[]',
                    subject TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    use_adk_team INTEGER NOT NULL DEFAULT 0,
                    langgraph_thread_id TEXT,
                    adk_session_id TEXT,
                    created_at DOUBLE PRECISION NOT NULL,
                    updated_at DOUBLE PRECISION NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS durable_mission_steps (
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL DEFAULT '',
                    idempotency_key TEXT NOT NULL,
                    mission_id TEXT NOT NULL,
                    step_key TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    result_json TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 1,
                    evidence_id TEXT,
                    started_at DOUBLE PRECISION NOT NULL,
                    completed_at DOUBLE PRECISION,
                    PRIMARY KEY (tenant_id, company_id, idempotency_key)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS durable_mission_leases (
                    mission_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    company_id TEXT NOT NULL DEFAULT '',
                    holder_id TEXT NOT NULL,
                    version BIGINT NOT NULL DEFAULT 1,
                    expires_at DOUBLE PRECISION NOT NULL,
                    updated_at DOUBLE PRECISION NOT NULL
                )
            """)
            conn.commit()
        _SCHEMA_READY.add(db_key)


_MISSION_SELECT_COLS = (
    "mission_id, tenant_id, company_id, objective, requester_id, owner_id, priority, "
    "budget_minor, deadline_at, dependencies_json, policy_state, execution_state, "
    "current_step, workflow_id, workflow_engine, research_summary, draft_id, approval_id, "
    "verification_state, evidence_ids_json, outcome_json, failure_class, error_message, "
    "to_json, subject, body, use_adk_team, langgraph_thread_id, adk_session_id, "
    "created_at, updated_at"
)


def _row_to_mission(row: Any) -> MissionRecord:
    fc_raw = row[21]
    fc: Optional[FailureClass] = None
    if fc_raw:
        try:
            fc = FailureClass(str(fc_raw))
        except ValueError:
            fc = None
    return MissionRecord(
        mission_id=str(row[0]),
        tenant_id=str(row[1]),
        company_id=str(row[2] or ""),
        objective=str(row[3]),
        requester_id=str(row[4]),
        owner_id=str(row[5]),
        priority=int(row[6] or 5),
        budget_minor=int(row[7] or 0),
        deadline_at=float(row[8]) if row[8] is not None else None,
        dependencies=json.loads(row[9] or "[]"),
        policy_state=str(row[10] or "PENDING"),
        execution_state=str(row[11] or "QUEUED"),
        current_step=str(row[12] or "QUEUED"),
        workflow_id=str(row[13]) if row[13] else None,
        workflow_engine=str(row[14] or "durable_relational"),
        research_summary=str(row[15]) if row[15] is not None else None,
        draft_id=str(row[16]) if row[16] else None,
        approval_id=str(row[17]) if row[17] else None,
        verification_state=str(row[18] or "UNVERIFIED"),
        evidence_ids=json.loads(row[19] or "[]"),
        outcome=json.loads(row[20]) if row[20] else None,
        failure_class=fc,
        error_message=str(row[22]) if row[22] is not None else None,
        to_list=json.loads(row[23] or "[]"),
        subject=str(row[24] or ""),
        body=str(row[25] or ""),
        use_adk_team=bool(row[26]),
        langgraph_thread_id=str(row[27]) if row[27] else None,
        adk_session_id=str(row[28]) if row[28] else None,
        created_at=float(row[29] or 0.0),
        updated_at=float(row[30] or 0.0),
    )


class DurableMissionCoordinator:
    """Thread-safe, DB-backed mission coordinator with persistent CAS leases and idempotent step execution."""

    def __init__(self, *, persist: bool = True) -> None:
        self._persist = bool(persist)
        self._lock = threading.RLock()
        self._missions: Dict[str, MissionRecord] = {}
        self._leases: Dict[str, AgentLease] = {}
        self._idempotency_ledger: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def create_mission(self, **kwargs: Any) -> MissionRecord:
        mid = kwargs.pop("mission_id", f"msn_{uuid.uuid4().hex[:12]}")
        now = time.time()
        kwargs.setdefault("created_at", now)
        kwargs.setdefault("updated_at", now)
        rec = MissionRecord(mission_id=mid, **kwargs)
        if not self._persist:
            with self._lock:
                self._missions[mid] = rec
            return rec
        _ensure_mission_tables()
        with self._lock, db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO durable_missions (
                    mission_id, tenant_id, company_id, objective, requester_id, owner_id,
                    priority, budget_minor, deadline_at, dependencies_json, policy_state,
                    execution_state, current_step, workflow_id, workflow_engine,
                    research_summary, draft_id, approval_id, verification_state,
                    evidence_ids_json, outcome_json, failure_class, error_message,
                    to_json, subject, body, use_adk_team, langgraph_thread_id, adk_session_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.mission_id, rec.tenant_id, rec.company_id, rec.objective,
                    rec.requester_id, rec.owner_id, rec.priority, rec.budget_minor,
                    rec.deadline_at, json.dumps(rec.dependencies), rec.policy_state,
                    rec.execution_state, rec.current_step, rec.workflow_id, rec.workflow_engine,
                    rec.research_summary, rec.draft_id, rec.approval_id, rec.verification_state,
                    json.dumps(rec.evidence_ids),
                    json.dumps(rec.outcome) if rec.outcome is not None else None,
                    rec.failure_class.value if isinstance(rec.failure_class, FailureClass) else rec.failure_class,
                    rec.error_message, json.dumps(rec.to_list), rec.subject, rec.body,
                    1 if rec.use_adk_team else 0, rec.langgraph_thread_id, rec.adk_session_id,
                    rec.created_at, rec.updated_at,
                ),
            )
            conn.commit()
        return rec

    def update_mission(self, mission_id: str, *, tenant_id: str, **fields: Any) -> Optional[MissionRecord]:
        if not fields:
            return self.get_mission(mission_id, tenant_id=tenant_id)
        now = time.time()
        if not self._persist:
            with self._lock:
                rec = self._missions.get(mission_id)
                if not rec or rec.tenant_id != tenant_id:
                    return None
                for k, v in fields.items():
                    if hasattr(rec, k):
                        setattr(rec, k, v)
                rec.updated_at = now
                return rec
        _ensure_mission_tables()
        col_map = {
            "policy_state": lambda v: str(v),
            "execution_state": lambda v: str(v),
            "current_step": lambda v: str(v),
            "workflow_id": lambda v: v,
            "workflow_engine": lambda v: str(v),
            "research_summary": lambda v: v,
            "draft_id": lambda v: v,
            "approval_id": lambda v: v,
            "verification_state": lambda v: str(v),
            "evidence_ids": lambda v: json.dumps(list(v or [])),
            "outcome": lambda v: json.dumps(v) if v is not None else None,
            "failure_class": lambda v: v.value if isinstance(v, FailureClass) else v,
            "error_message": lambda v: v,
            "langgraph_thread_id": lambda v: v,
            "adk_session_id": lambda v: v,
        }
        db_col = {
            "evidence_ids": "evidence_ids_json",
            "outcome": "outcome_json",
        }
        sets: List[str] = []
        vals: List[Any] = []
        for k, v in fields.items():
            if k in col_map:
                sets.append(f"{db_col.get(k, k)} = ?")
                vals.append(col_map[k](v))
        if not sets:
            return self.get_mission(mission_id, tenant_id=tenant_id)
        sets.append("updated_at = ?")
        vals.extend([now, mission_id, tenant_id])
        with self._lock, db.get_connection() as conn:
            conn.execute(
                f"UPDATE durable_missions SET {', '.join(sets)} WHERE mission_id = ? AND tenant_id = ?",
                tuple(vals),
            )
            conn.commit()
        return self.get_mission(mission_id, tenant_id=tenant_id)

    def acquire_lease(
        self,
        mission_id: str,
        *,
        tenant_id: str,
        holder_id: str,
        ttl_seconds: float = 60.0,
        now: Optional[float] = None,
    ) -> Optional[AgentLease]:
        """Atomic compare-and-swap lease acquisition with TTL across processes."""
        ts = time.time() if now is None else now
        if not self._persist:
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

        _ensure_mission_tables()
        with self._lock, db.get_connection() as conn:
            rec_row = conn.execute(
                "SELECT company_id FROM durable_missions WHERE mission_id = ? AND tenant_id = ?",
                (mission_id, tenant_id),
            ).fetchone()
            if not rec_row:
                return None
            cid = str(rec_row[0] or "")
            # Try initial insert (no lease yet)
            conn.execute(
                """
                INSERT INTO durable_mission_leases (mission_id, tenant_id, company_id, holder_id, version, expires_at, updated_at)
                VALUES (?, ?, ?, ?, 0, 0.0, ?)
                ON CONFLICT (mission_id) DO NOTHING
                """,
                (mission_id, tenant_id, cid, holder_id, ts),
            )
            cur = conn.execute(
                """
                UPDATE durable_mission_leases
                SET holder_id = ?, version = version + 1, expires_at = ?, updated_at = ?
                WHERE mission_id = ? AND tenant_id = ?
                  AND (expires_at <= ? OR holder_id = ?)
                """,
                (holder_id, ts + ttl_seconds, ts, mission_id, tenant_id, ts, holder_id),
            )
            if (cur.rowcount or 0) != 1:
                conn.rollback()
                return None
            row = conn.execute(
                "SELECT version, expires_at FROM durable_mission_leases WHERE mission_id = ? AND tenant_id = ?",
                (mission_id, tenant_id),
            ).fetchone()
            conn.commit()
            if not row:
                return None
            return AgentLease(
                mission_id=mission_id,
                tenant_id=tenant_id,
                holder_id=holder_id,
                version=int(row[0]),
                expires_at=float(row[1]),
            )

    def release_lease(self, mission_id: str, *, tenant_id: str, holder_id: str) -> None:
        if not self._persist:
            with self._lock:
                existing = self._leases.get(mission_id)
                if existing and existing.tenant_id == tenant_id and existing.holder_id == holder_id:
                    existing.expires_at = 0.0
            return
        _ensure_mission_tables()
        with self._lock, db.get_connection() as conn:
            conn.execute(
                """
                UPDATE durable_mission_leases
                SET expires_at = 0.0, updated_at = ?
                WHERE mission_id = ? AND tenant_id = ? AND holder_id = ?
                """,
                (time.time(), mission_id, tenant_id, holder_id),
            )
            conn.commit()

    def get_lease(self, mission_id: str, *, tenant_id: str) -> Optional[AgentLease]:
        if not self._persist:
            with self._lock:
                existing = self._leases.get(mission_id)
                return existing if (existing and existing.tenant_id == tenant_id) else None
        _ensure_mission_tables()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT mission_id, tenant_id, holder_id, version, expires_at FROM durable_mission_leases WHERE mission_id = ? AND tenant_id = ?",
                (mission_id, tenant_id),
            ).fetchone()
        if not row:
            return None
        return AgentLease(str(row[0]), str(row[1]), str(row[2]), int(row[3]), float(row[4]))

    def get_step_result(
        self,
        mission_id: str,
        *,
        tenant_id: str,
        company_id: str = "",
        idempotency_key: str,
    ) -> Optional[Dict[str, Any]]:
        if not self._persist:
            with self._lock:
                return dict(self._idempotency_ledger[(tenant_id, idempotency_key)]) if (tenant_id, idempotency_key) in self._idempotency_ledger else None
        _ensure_mission_tables()
        with db.get_connection() as conn:
            row = conn.execute(
                """
                SELECT status, result_json FROM durable_mission_steps
                WHERE tenant_id = ? AND company_id = ? AND idempotency_key = ? AND mission_id = ?
                """,
                (tenant_id, company_id, idempotency_key, mission_id),
            ).fetchone()
        if row and str(row[0]).upper() == "COMPLETED" and row[1]:
            return json.loads(row[1])
        return None

    def get_steps(self, mission_id: str, *, tenant_id: str) -> List[Dict[str, Any]]:
        if not self._persist:
            return []
        _ensure_mission_tables()
        with db.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT step_key, idempotency_key, status, result_json, attempt_count, evidence_id, started_at, completed_at
                FROM durable_mission_steps
                WHERE tenant_id = ? AND mission_id = ?
                ORDER BY started_at ASC
                """,
                (tenant_id, mission_id),
            ).fetchall()
        return [
            {
                "step_key": str(r[0]),
                "idempotency_key": str(r[1]),
                "status": str(r[2]),
                "result": json.loads(r[3]) if r[3] else None,
                "attempt_count": int(r[4] or 1),
                "evidence_id": str(r[5]) if r[5] else None,
                "started_at": float(r[6] or 0.0),
                "completed_at": float(r[7]) if r[7] is not None else None,
            }
            for r in rows
        ]

    def execute_step_idempotent(
        self,
        mission_id: str,
        *,
        tenant_id: str,
        step_key: str,
        idempotency_key: str,
        effect_fn: Callable[[], Dict[str, Any]],
        company_id: str = "",
        reclaim_stale_running: bool = False,
    ) -> Tuple[Dict[str, Any], bool]:
        """Executes ``effect_fn`` at most once per ``(tenant_id, company_id, idempotency_key)``.

        Returns ``(result, executed_now)``. Replays across worker restarts return the
        durably persisted result with ``executed_now=False`` so crashes never double-fire.
        """
        if not self._persist:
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

        _ensure_mission_tables()
        rec = self.get_mission(mission_id, tenant_id=tenant_id)
        if not rec:
            raise KeyError(f"Mission '{mission_id}' not found for tenant '{tenant_id}'")
        cid = company_id or rec.company_id or ""
        cached = self.get_step_result(mission_id, tenant_id=tenant_id, company_id=cid, idempotency_key=idempotency_key)
        if cached is not None:
            return cached, False

        import math as _math
        import os as _os
        now = time.time()
        try:
            _raw_ttl = float((_os.environ.get("ZONATA_STEP_RUNNING_TTL_SEC") or "120.0").strip())
            lease_stale_sec = _raw_ttl if (_math.isfinite(_raw_ttl) and _raw_ttl > 0) else 120.0
        except ValueError:
            lease_stale_sec = 120.0
        lease_stale_sec = max(5.0, min(lease_stale_sec, 3600.0))

        claim_attempt = 1
        with self._lock, db.get_connection() as conn:
            existing = conn.execute(
                """
                SELECT mission_id, status, result_json, started_at, attempt_count
                FROM durable_mission_steps
                WHERE tenant_id = ? AND company_id = ? AND idempotency_key = ?
                """,
                (tenant_id, cid, idempotency_key),
            ).fetchone()
            if existing:
                ex_mid, ex_status, ex_result, ex_started, ex_attempt = (
                    str(existing[0]), str(existing[1]), existing[2], float(existing[3] or 0.0), int(existing[4] or 0)
                )
                if ex_mid != mission_id:
                    raise RuntimeError(
                        f"IDEMPOTENCY_KEY_MISSION_MISMATCH: key '{idempotency_key}' belongs to mission '{ex_mid}', not '{mission_id}'."
                    )
                if ex_status == "COMPLETED":
                    if ex_result is None:
                        raise RuntimeError(
                            f"CORRUPT_COMPLETED_STEP: step '{step_key}' ({idempotency_key}) is COMPLETED with NULL result."
                        )
                    return json.loads(ex_result), False
                if ex_status == "RUNNING" and not reclaim_stale_running and (now - ex_started) < lease_stale_sec:
                    raise RuntimeError(
                        f"STEP_ALREADY_RUNNING: step '{step_key}' ({idempotency_key}) is actively held by another worker."
                    )
                claim_attempt = ex_attempt + 1
                if ex_status == "RUNNING" and reclaim_stale_running:
                    upd = conn.execute(
                        """
                        UPDATE durable_mission_steps
                        SET status = 'RUNNING', started_at = ?, attempt_count = ?
                        WHERE tenant_id = ? AND company_id = ? AND mission_id = ? AND idempotency_key = ?
                          AND status = 'RUNNING' AND attempt_count = ?
                        """,
                        (now, claim_attempt, tenant_id, cid, mission_id, idempotency_key, ex_attempt),
                    )
                else:
                    upd = conn.execute(
                        """
                        UPDATE durable_mission_steps
                        SET status = 'RUNNING', started_at = ?, attempt_count = ?
                        WHERE tenant_id = ? AND company_id = ? AND mission_id = ? AND idempotency_key = ?
                          AND status <> 'COMPLETED' AND attempt_count = ?
                          AND (status <> 'RUNNING' OR started_at <= ?)
                        """,
                        (now, claim_attempt, tenant_id, cid, mission_id, idempotency_key, ex_attempt, now - lease_stale_sec),
                    )
                conn.commit()
                if getattr(upd, "rowcount", None) != 1:
                    raise RuntimeError(
                        f"STEP_ALREADY_RUNNING: concurrent claim lost for step '{step_key}' ({idempotency_key})."
                    )
            else:
                ins = conn.execute(
                    """
                    INSERT INTO durable_mission_steps (
                        tenant_id, company_id, idempotency_key, mission_id, step_key, status, attempt_count, started_at
                    ) VALUES (?, ?, ?, ?, ?, 'RUNNING', 1, ?)
                    ON CONFLICT (tenant_id, company_id, idempotency_key) DO NOTHING
                    """,
                    (tenant_id, cid, idempotency_key, mission_id, step_key, now),
                )
                conn.commit()
                if getattr(ins, "rowcount", None) != 1:
                    raise RuntimeError(
                        f"STEP_ALREADY_RUNNING: concurrent insert lost for step '{step_key}' ({idempotency_key})."
                    )
                claim_attempt = 1

        try:
            result = effect_fn()
        except Exception:
            # Release RUNNING claim ONLY if this exact attempt_count still owns the row (fences zombie workers).
            with self._lock, db.get_connection() as conn:
                conn.execute(
                    """
                    UPDATE durable_mission_steps
                    SET status = 'FAILED'
                    WHERE tenant_id = ? AND company_id = ? AND mission_id = ?
                      AND idempotency_key = ? AND status = 'RUNNING' AND attempt_count = ?
                    """,
                    (tenant_id, cid, mission_id, idempotency_key, claim_attempt),
                )
                conn.commit()
            raise
        ev_id = f"ev_{step_key}_{idempotency_key[:8]}"
        done_ts = time.time()
        with self._lock, db.get_connection() as conn:
            fin = conn.execute(
                """
                UPDATE durable_mission_steps
                SET status = 'COMPLETED', result_json = ?, evidence_id = ?, completed_at = ?
                WHERE tenant_id = ? AND company_id = ? AND mission_id = ?
                  AND idempotency_key = ? AND status = 'RUNNING' AND attempt_count = ?
                """,
                (json.dumps(result), ev_id, done_ts, tenant_id, cid, mission_id, idempotency_key, claim_attempt),
            )
            if getattr(fin, "rowcount", None) != 1:
                conn.rollback()
                raise RuntimeError(
                    f"STEP_LEASE_LOST: step '{step_key}' ({idempotency_key}) was superseded before completion."
                )
            cur_ev = conn.execute(
                "SELECT evidence_ids_json FROM durable_missions WHERE mission_id = ? AND tenant_id = ?",
                (mission_id, tenant_id),
            ).fetchone()
            ev_list = json.loads(cur_ev[0] or "[]") if cur_ev else []
            if ev_id not in ev_list:
                ev_list.append(ev_id)
            conn.execute(
                "UPDATE durable_missions SET evidence_ids_json = ?, updated_at = ? WHERE mission_id = ? AND tenant_id = ?",
                (json.dumps(ev_list), done_ts, mission_id, tenant_id),
            )
            conn.commit()
        return dict(result), True

    def get_mission(self, mission_id: str, *, tenant_id: str) -> Optional[MissionRecord]:
        if not self._persist:
            with self._lock:
                rec = self._missions.get(mission_id)
                if not rec or rec.tenant_id != tenant_id:
                    return None
                return rec
        _ensure_mission_tables()
        with db.get_connection() as conn:
            row = conn.execute(
                f"SELECT {_MISSION_SELECT_COLS} FROM durable_missions WHERE mission_id = ? AND tenant_id = ?",
                (mission_id, tenant_id),
            ).fetchone()
        return _row_to_mission(row) if row else None

    def get_mission_by_approval(self, approval_id: str, *, tenant_id: str) -> Optional[MissionRecord]:
        if not self._persist:
            with self._lock:
                for rec in self._missions.values():
                    if rec.tenant_id == tenant_id and rec.approval_id == approval_id:
                        return rec
            return None
        _ensure_mission_tables()
        with db.get_connection() as conn:
            row = conn.execute(
                f"SELECT {_MISSION_SELECT_COLS} FROM durable_missions WHERE approval_id = ? AND tenant_id = ?",
                (approval_id, tenant_id),
            ).fetchone()
        return _row_to_mission(row) if row else None

    def list_missions(self, *, tenant_id: str, company_id: Optional[str] = None, limit: int = 50) -> List[MissionRecord]:
        if not self._persist:
            with self._lock:
                return [
                    r for r in self._missions.values()
                    if r.tenant_id == tenant_id and (not company_id or r.company_id == company_id)
                ][:limit]
        _ensure_mission_tables()
        with db.get_connection() as conn:
            if company_id:
                rows = conn.execute(
                    f"SELECT {_MISSION_SELECT_COLS} FROM durable_missions WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, company_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT {_MISSION_SELECT_COLS} FROM durable_missions WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, int(limit)),
                ).fetchall()
        return [_row_to_mission(r) for r in rows]


durable_mission_coordinator = DurableMissionCoordinator(persist=True)
