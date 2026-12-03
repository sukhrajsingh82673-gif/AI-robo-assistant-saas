"""Phase 5: owner goal engine (goal -> persisted plan -> execution -> variance)
and an idempotent payment guard.

Additive Step 11 code. State is persisted through ``core.db.db`` so the same
module works on SQLite (tests) and PostgreSQL (production, migration 0042).
Runtime DDL mirrors the existing Step 11 modules (e.g. ``core.autonomy_governor``)
so a fresh SQLite database is usable without running the migration files.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db

GOAL_STATUSES = {"DRAFT", "PLANNED", "EXECUTING", "COMPLETED", "BLOCKED", "CANCELLED"}
TASK_STATUSES = {"PENDING", "COMPLETED", "BLOCKED", "SKIPPED", "FAILED"}

_GOAL_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS owner_goals (
        goal_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        title TEXT NOT NULL,
        objective TEXT NOT NULL DEFAULT '',
        metric TEXT NOT NULL DEFAULT 'revenue',
        target_value REAL NOT NULL DEFAULT 0.0,
        deadline TEXT,
        status TEXT NOT NULL DEFAULT 'DRAFT',
        autonomy_level TEXT NOT NULL DEFAULT 'A1',
        created_by TEXT NOT NULL DEFAULT 'owner',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS goal_plans (
        plan_id TEXT PRIMARY KEY,
        goal_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        steps_json TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'DRAFT',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS goal_tasks (
        task_id TEXT PRIMARY KEY,
        plan_id TEXT NOT NULL,
        goal_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        seq INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL,
        task_type TEXT NOT NULL DEFAULT 'generic',
        requires_evidence INTEGER NOT NULL DEFAULT 0,
        evidence_ref TEXT,
        owner_type TEXT NOT NULL DEFAULT 'AI_EMPLOYEE',
        status TEXT NOT NULL DEFAULT 'PENDING',
        blockers_json TEXT NOT NULL DEFAULT '[]',
        idempotency_key TEXT,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS goal_task_events (
        event_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS goal_variance_reports (
        report_id TEXT PRIMARY KEY,
        goal_id TEXT NOT NULL,
        plan_id TEXT,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        target_value REAL NOT NULL,
        actual_value REAL NOT NULL,
        variance_abs REAL NOT NULL,
        variance_pct REAL,
        status TEXT NOT NULL,
        detail_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS payment_intents (
        payment_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        vendor_id TEXT NOT NULL,
        invoice_ref TEXT NOT NULL,
        amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        idempotency_key TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PAID',
        created_at REAL NOT NULL,
        UNIQUE (tenant_id, company_id, idempotency_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_owner_goals_scope ON owner_goals(tenant_id, company_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_goal_tasks_plan ON goal_tasks(plan_id, seq)",
    "CREATE INDEX IF NOT EXISTS idx_payment_intents_natural ON payment_intents(tenant_id, company_id, vendor_id, invoice_ref, amount, currency)",
]


class GoalEngineError(Exception):
    """Raised for invalid goal/plan/task transitions."""


class MissingEvidenceError(GoalEngineError):
    """Raised when a task requires evidence that has not been supplied."""


def _now() -> float:
    return time.time()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class OwnerGoalEngine:
    """Turns an owner goal into a persisted plan, executes it, reports variance."""

    def __init__(self, tenant_id: str = "tnt_primary", company_id: str = "default"):
        self.tenant_id = tenant_id
        self.company_id = company_id
        self._init_db()

    def _init_db(self) -> None:
        with db.get_connection() as conn:
            for statement in _GOAL_SCHEMA:
                conn.execute(statement)
            conn.commit()

    # ------------------------------------------------------------------ goals
    def create_goal(
        self,
        title: str,
        objective: str = "",
        metric: str = "revenue",
        target_value: float = 0.0,
        deadline: Optional[str] = None,
        autonomy_level: str = "A1",
        created_by: str = "owner",
    ) -> Dict[str, Any]:
        if not title or not str(title).strip():
            raise GoalEngineError("goal title is required")
        goal_id = _new_id("goal")
        now = _now()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO owner_goals (goal_id, tenant_id, company_id, title, objective, metric, "
                "target_value, deadline, status, autonomy_level, created_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    goal_id,
                    self.tenant_id,
                    self.company_id,
                    str(title).strip(),
                    objective or "",
                    metric,
                    float(target_value),
                    deadline,
                    "DRAFT",
                    autonomy_level,
                    created_by,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_goal(goal_id)

    def get_goal(self, goal_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM owner_goals WHERE goal_id=? AND tenant_id=? AND company_id=?",
                (goal_id, self.tenant_id, self.company_id),
            ).fetchone()
        return dict(row) if row else None

    def list_goals(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT * FROM owner_goals WHERE tenant_id=? AND company_id=?"
        params: List[Any] = [self.tenant_id, self.company_id]
        if status:
            query += " AND status=?"
            params.append(status)
        query += " ORDER BY created_at"
        with db.get_connection() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def _set_goal_status(self, goal_id: str, status: str) -> None:
        if status not in GOAL_STATUSES:
            raise GoalEngineError(f"invalid goal status: {status}")
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE owner_goals SET status=?, updated_at=? WHERE goal_id=? AND tenant_id=? AND company_id=?",
                (status, _now(), goal_id, self.tenant_id, self.company_id),
            )
            conn.commit()

    # ------------------------------------------------------------------ plans
    def plan_goal(self, goal_id: str, steps: List[Dict[str, Any]]) -> Dict[str, Any]:
        goal = self.get_goal(goal_id)
        if not goal:
            raise GoalEngineError(f"unknown goal: {goal_id}")
        if not steps:
            raise GoalEngineError("a plan requires at least one step")
        plan_id = _new_id("plan")
        now = _now()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO goal_plans (plan_id, goal_id, tenant_id, company_id, version, steps_json, "
                "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    goal_id,
                    self.tenant_id,
                    self.company_id,
                    1,
                    _json(steps),
                    "DRAFT",
                    now,
                    now,
                ),
            )
            conn.commit()
        for seq, step in enumerate(steps):
            self.add_task(
                plan_id,
                step.get("title", f"step {seq + 1}"),
                task_type=step.get("task_type", "generic"),
                requires_evidence=bool(step.get("requires_evidence", False)),
                evidence_ref=step.get("evidence_ref"),
                owner_type=step.get("owner_type", "AI_EMPLOYEE"),
                idempotency_key=step.get("idempotency_key"),
                seq=seq,
            )
        self._set_goal_status(goal_id, "PLANNED")
        return self.get_plan(plan_id)

    def get_plan(self, plan_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM goal_plans WHERE plan_id=? AND tenant_id=? AND company_id=?",
                (plan_id, self.tenant_id, self.company_id),
            ).fetchone()
        if not row:
            return None
        plan = dict(row)
        plan["steps"] = _loads(plan.pop("steps_json", "[]"), [])
        plan["tasks"] = self.list_tasks(plan_id)
        return plan

    def add_task(
        self,
        plan_id: str,
        title: str,
        task_type: str = "generic",
        requires_evidence: bool = False,
        evidence_ref: Optional[str] = None,
        owner_type: str = "AI_EMPLOYEE",
        idempotency_key: Optional[str] = None,
        seq: Optional[int] = None,
    ) -> Dict[str, Any]:
        with db.get_connection() as conn:
            plan = conn.execute(
                "SELECT goal_id FROM goal_plans WHERE plan_id=? AND tenant_id=? AND company_id=?",
                (plan_id, self.tenant_id, self.company_id),
            ).fetchone()
        if not plan:
            raise GoalEngineError(f"unknown plan: {plan_id}")
        if seq is None:
            with db.get_connection() as conn:
                count_row = conn.execute(
                    "SELECT COUNT(*) AS c FROM goal_tasks WHERE plan_id=?", (plan_id,)
                ).fetchone()
            seq = int(count_row["c"]) if count_row else 0
        task_id = _new_id("task")
        now = _now()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO goal_tasks (task_id, plan_id, goal_id, tenant_id, company_id, seq, title, "
                "task_type, requires_evidence, evidence_ref, owner_type, status, blockers_json, "
                "idempotency_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    plan_id,
                    plan["goal_id"],
                    self.tenant_id,
                    self.company_id,
                    int(seq),
                    title,
                    task_type,
                    1 if requires_evidence else 0,
                    evidence_ref,
                    owner_type,
                    "PENDING",
                    "[]",
                    idempotency_key,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM goal_tasks WHERE task_id=? AND tenant_id=? AND company_id=?",
                (task_id, self.tenant_id, self.company_id),
            ).fetchone()
        if not row:
            return None
        task = dict(row)
        task["requires_evidence"] = bool(task.get("requires_evidence"))
        task["blockers"] = _loads(task.pop("blockers_json", "[]"), [])
        return task

    def list_tasks(self, plan_id: str) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM goal_tasks WHERE plan_id=? AND tenant_id=? AND company_id=? ORDER BY seq",
                (plan_id, self.tenant_id, self.company_id),
            ).fetchall()
        tasks = []
        for row in rows:
            task = dict(row)
            task["requires_evidence"] = bool(task.get("requires_evidence"))
            task["blockers"] = _loads(task.pop("blockers_json", "[]"), [])
            tasks.append(task)
        return tasks

    def _record_event(self, task: Dict[str, Any], event_type: str, payload: Dict[str, Any]) -> None:
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO goal_task_events (event_id, task_id, tenant_id, company_id, event_type, "
                "payload_json, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    _new_id("evt"),
                    task["task_id"],
                    self.tenant_id,
                    self.company_id,
                    event_type,
                    _json(payload),
                    _now(),
                ),
            )
            conn.commit()

    def _mark_task(self, task_id: str, status: str, blockers: Optional[List[str]] = None) -> None:
        if status not in TASK_STATUSES:
            raise GoalEngineError(f"invalid task status: {status}")
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE goal_tasks SET status=?, blockers_json=?, updated_at=? WHERE task_id=? "
                "AND tenant_id=? AND company_id=?",
                (status, _json(blockers or []), _now(), task_id, self.tenant_id, self.company_id),
            )
            conn.commit()

    def _set_plan_status(self, plan_id: str, status: str) -> None:
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE goal_plans SET status=?, updated_at=? WHERE plan_id=? AND tenant_id=? AND company_id=?",
                (status, _now(), plan_id, self.tenant_id, self.company_id),
            )
            conn.commit()

    def execute_plan(
        self,
        plan_id: str,
        governor: Optional[Any] = None,
        employee_id: Optional[str] = None,
        action_type: Optional[str] = None,
        spend_usd: float = 0.0,
    ) -> Dict[str, Any]:
        """Executes pending tasks in order.

        A task that requires evidence but has none blocks the plan and every
        downstream step (missing evidence stops the workflow). An autonomy
        governor, when supplied, is consulted before each task executes.
        """
        plan = self.get_plan(plan_id)
        if not plan:
            raise GoalEngineError(f"unknown plan: {plan_id}")
        self._set_plan_status(plan_id, "ACTIVE")
        self._set_goal_status(plan["goal_id"], "EXECUTING")
        completed = 0
        for task in plan["tasks"]:
            if task["status"] != "PENDING":
                continue
            if task["requires_evidence"] and not task.get("evidence_ref"):
                blocker = f"evidence required but missing for task '{task['title']}'"
                self._mark_task(task["task_id"], "BLOCKED", [blocker])
                self._record_event(task, "EVIDENCE_MISSING", {"blocker": blocker})
                self._set_plan_status(plan_id, "BLOCKED")
                self._set_goal_status(plan["goal_id"], "BLOCKED")
                return {
                    "status": "BLOCKED",
                    "plan_id": plan_id,
                    "goal_id": plan["goal_id"],
                    "blocked_task_id": task["task_id"],
                    "reason": blocker,
                    "completed_tasks": completed,
                }
            if governor is not None and employee_id:
                try:
                    governor.verify_action_autonomy(
                        employee_id,
                        action_type or task.get("task_type", "generic"),
                        True,
                        float(spend_usd or 0.0),
                    )
                except Exception as exc:  # AutonomyViolationError and subclasses
                    blocker = f"autonomy blocked: {exc}"
                    self._mark_task(task["task_id"], "BLOCKED", [blocker])
                    self._record_event(task, "AUTONOMY_BLOCKED", {"blocker": blocker})
                    self._set_plan_status(plan_id, "BLOCKED")
                    self._set_goal_status(plan["goal_id"], "BLOCKED")
                    return {
                        "status": "BLOCKED",
                        "plan_id": plan_id,
                        "goal_id": plan["goal_id"],
                        "blocked_task_id": task["task_id"],
                        "reason": blocker,
                        "completed_tasks": completed,
                    }
            self._mark_task(task["task_id"], "COMPLETED")
            self._record_event(task, "COMPLETED", {"seq": task.get("seq")})
            completed += 1
        self._set_plan_status(plan_id, "COMPLETED")
        self._set_goal_status(plan["goal_id"], "COMPLETED")
        return {
            "status": "COMPLETED",
            "plan_id": plan_id,
            "goal_id": plan["goal_id"],
            "completed_tasks": completed,
        }

    # --------------------------------------------------------------- variance
    def record_variance(self, goal_id: str, actual_value: float, detail: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        goal = self.get_goal(goal_id)
        if not goal:
            raise GoalEngineError(f"unknown goal: {goal_id}")
        target = float(goal.get("target_value") or 0.0)
        actual = float(actual_value)
        variance_abs = actual - target
        variance_pct = (variance_abs / target) if target else None
        status = "MET" if actual >= target else "MISSED"
        plan_row = None
        with db.get_connection() as conn:
            plan_row = conn.execute(
                "SELECT plan_id FROM goal_plans WHERE goal_id=? AND tenant_id=? AND company_id=? "
                "ORDER BY created_at DESC LIMIT 1",
                (goal_id, self.tenant_id, self.company_id),
            ).fetchone()
        report_id = _new_id("var")
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO goal_variance_reports (report_id, goal_id, plan_id, tenant_id, company_id, "
                "target_value, actual_value, variance_abs, variance_pct, status, detail_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    report_id,
                    goal_id,
                    plan_row["plan_id"] if plan_row else None,
                    self.tenant_id,
                    self.company_id,
                    target,
                    actual,
                    variance_abs,
                    variance_pct,
                    status,
                    _json(detail or {}),
                    _now(),
                ),
            )
            conn.commit()
        return {
            "report_id": report_id,
            "goal_id": goal_id,
            "target_value": target,
            "actual_value": actual,
            "variance_abs": variance_abs,
            "variance_pct": variance_pct,
            "status": status,
        }

    def latest_variance(self, goal_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM goal_variance_reports WHERE goal_id=? AND tenant_id=? AND company_id=? "
                "ORDER BY created_at DESC LIMIT 1",
                (goal_id, self.tenant_id, self.company_id),
            ).fetchone()
        if not row:
            return None
        report = dict(row)
        report["detail"] = _loads(report.pop("detail_json", "{}"), {})
        return report


class PaymentGuard:
    """Idempotent payment submission.

    A repeated idempotency key *or* a repeated natural key
    (tenant, company, vendor, invoice, amount, currency) is refused so a retry
    can never move money twice.
    """

    def __init__(self, tenant_id: str = "tnt_primary", company_id: str = "default"):
        self.tenant_id = tenant_id
        self.company_id = company_id
        self._init_db()

    def _init_db(self) -> None:
        with db.get_connection() as conn:
            for statement in _GOAL_SCHEMA:
                conn.execute(statement)
            conn.commit()

    def _existing(self, vendor_id: str, invoice_ref: str, amount: float, currency: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM payment_intents WHERE tenant_id=? AND company_id=? AND vendor_id=? "
                "AND invoice_ref=? AND amount=? AND currency=? LIMIT 1",
                (self.tenant_id, self.company_id, vendor_id, invoice_ref, float(amount), currency),
            ).fetchone()
        return dict(row) if row else None

    def _existing_by_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM payment_intents WHERE tenant_id=? AND company_id=? AND idempotency_key=? LIMIT 1",
                (self.tenant_id, self.company_id, idempotency_key),
            ).fetchone()
        return dict(row) if row else None

    def submit_payment(
        self,
        vendor_id: str,
        invoice_ref: str,
        amount: float,
        currency: str = "USD",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if amount is None or float(amount) <= 0:
            raise GoalEngineError("payment amount must be positive")
        key = idempotency_key or _new_id("paykey")
        existing = self._existing_by_key(key) or self._existing(vendor_id, invoice_ref, amount, currency)
        if existing:
            return {
                "status": "DUPLICATE_BLOCKED",
                "payment_id": existing["payment_id"],
                "idempotency_key": key,
                "reason": "duplicate payment (idempotency or natural key)",
            }
        payment_id = _new_id("pay")
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO payment_intents (payment_id, tenant_id, company_id, vendor_id, invoice_ref, "
                "amount, currency, idempotency_key, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    payment_id,
                    self.tenant_id,
                    self.company_id,
                    vendor_id,
                    invoice_ref,
                    float(amount),
                    currency,
                    key,
                    "PAID",
                    _now(),
                ),
            )
            conn.commit()
        return {
            "status": "CREATED",
            "payment_id": payment_id,
            "idempotency_key": key,
            "amount": float(amount),
            "currency": currency,
        }

    def list_payments(self) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM payment_intents WHERE tenant_id=? AND company_id=? ORDER BY created_at",
                (self.tenant_id, self.company_id),
            ).fetchall()
        return [dict(r) for r in rows]
