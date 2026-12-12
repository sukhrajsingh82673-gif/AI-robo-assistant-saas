"""Phase 5 owner cockpit: a single, persisted view of cash, profit, forecast,
risks and the decisions an owner must make today."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db

_COCKPIT_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS owner_cockpit_snapshots (
        snapshot_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        company_id TEXT NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        cash REAL NOT NULL DEFAULT 0.0,
        revenue REAL NOT NULL DEFAULT 0.0,
        expenses REAL NOT NULL DEFAULT 0.0,
        profit REAL NOT NULL DEFAULT 0.0,
        forecast REAL NOT NULL DEFAULT 0.0,
        kpis_json TEXT NOT NULL DEFAULT '{}',
        risks_json TEXT NOT NULL DEFAULT '[]',
        decisions_json TEXT NOT NULL DEFAULT '[]',
        created_at REAL NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_cockpit_scope ON owner_cockpit_snapshots(tenant_id, company_id, created_at)",
]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class OwnerCockpit:
    def __init__(self, tenant_id: str = "tnt_primary", company_id: str = "default"):
        self.tenant_id = tenant_id
        self.company_id = company_id
        with db.get_connection() as conn:
            if db.is_postgresql() and db.pg_tables_ready(conn, "owner_cockpit_snapshots"):
                return
            for statement in _COCKPIT_SCHEMA:
                conn.execute(statement)
            conn.commit()

    def _blocked_tasks(self) -> List[Dict[str, Any]]:
        try:
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT task_id, goal_id, title, blockers_json FROM goal_tasks "
                    "WHERE tenant_id=? AND company_id=? AND status='BLOCKED' ORDER BY created_at",
                    (self.tenant_id, self.company_id),
                ).fetchall()
        except Exception:
            return []
        out = []
        for row in rows:
            item = dict(row)
            item["blockers"] = _loads(item.pop("blockers_json", "[]"), [])
            out.append(item)
        return out

    def _goal_decisions(self) -> List[Dict[str, Any]]:
        try:
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT goal_id, title, status, autonomy_level FROM owner_goals "
                    "WHERE tenant_id=? AND company_id=? AND status IN ('PLANNED','EXECUTING','BLOCKED') "
                    "ORDER BY created_at",
                    (self.tenant_id, self.company_id),
                ).fetchall()
        except Exception:
            return []
        decisions = []
        for row in rows:
            item = dict(row)
            needs = []
            if item["status"] == "BLOCKED":
                needs.append("unblock: missing evidence or approvals")
            elif item["status"] == "PLANNED":
                needs.append("approve plan to start execution")
            decisions.append({"goal_id": item["goal_id"], "title": item["title"], "status": item["status"], "needs": needs})
        return decisions

    def build_snapshot(
        self,
        ledger_entries: Optional[List[Dict[str, Any]]] = None,
        days: float = 30.0,
        currency: str = "USD",
    ) -> Dict[str, Any]:
        entries = ledger_entries or []
        inflow = 0.0
        outflow = 0.0
        revenue = 0.0
        expenses = 0.0
        for entry in entries:
            amount = float(entry.get("amount", 0.0) or 0.0)
            kind = str(entry.get("type", "")).lower()
            category = str(entry.get("category", "")).lower()
            if kind in ("inflow", "credit", "receipt"):
                inflow += amount
                if category in ("revenue", "sales", "income"):
                    revenue += amount
            elif kind in ("outflow", "debit", "payment"):
                outflow += amount
                expenses += amount
        cash = inflow - outflow
        profit = revenue - expenses
        period = max(float(days or 30.0), 1.0)
        forecast = (profit / period) * 30.0

        blocked = self._blocked_tasks()
        risks: List[Dict[str, Any]] = [
            {
                "type": "EVIDENCE_BLOCKED_TASK",
                "detail": task["title"],
                "goal_id": task.get("goal_id"),
                "blockers": task.get("blockers", []),
            }
            for task in blocked
        ]
        if cash < 0:
            risks.append({"type": "NEGATIVE_CASH", "detail": f"cash balance {cash:.2f} {currency}"})
        if forecast < 0:
            risks.append({"type": "NEGATIVE_FORECAST", "detail": f"30-day forecast {forecast:.2f} {currency}"})

        expiring: List[Dict[str, Any]] = []
        try:
            from core.company_setup.profile import expiring_licences
            expiring = expiring_licences(self.tenant_id, self.company_id, within_days=30)
            for lic in expiring:
                days_rem = lic.get("days_remaining")
                risks.append({
                    "type": "EXPIRING_LICENCE",
                    "licence_id": lic.get("id"),
                    "expiry_date": lic.get("expiry_date"),
                    "days_remaining": days_rem,
                    "detail": f"Licence '{lic.get('licence_type')}' expires on {lic.get('expiry_date')} ({days_rem}d remaining)",
                })
        except Exception:
            expiring = []

        decisions = self._goal_decisions()
        kpis = {
            "cash": cash,
            "profit": profit,
            "forecast_next_30d": forecast,
            "blocked_tasks": len(blocked),
            "open_decisions": len(decisions),
            "expiring_licences": len(expiring),
            "currency": currency,
        }
        snapshot_id = f"cockpit_{uuid.uuid4().hex}"
        created_at = time.time()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO owner_cockpit_snapshots (snapshot_id, tenant_id, company_id, currency, cash, "
                "revenue, expenses, profit, forecast, kpis_json, risks_json, decisions_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    snapshot_id,
                    self.tenant_id,
                    self.company_id,
                    currency,
                    cash,
                    revenue,
                    expenses,
                    profit,
                    forecast,
                    _json(kpis),
                    _json(risks),
                    _json(decisions),
                    created_at,
                ),
            )
            conn.commit()
        return {
            "snapshot_id": snapshot_id,
            "tenant_id": self.tenant_id,
            "company_id": self.company_id,
            "currency": currency,
            "cash": cash,
            "revenue": revenue,
            "expenses": expenses,
            "profit": profit,
            "forecast_next_30d": forecast,
            "kpis": kpis,
            "risks": risks,
            "expiring_licences": expiring,
            "decisions": decisions,
            "created_at": created_at,
        }

    def owner_view(self, view: str = "cockpit") -> Dict[str, Any]:
        """Owner-facing aliases used by /api/owner/*."""
        snapshot = self.latest_snapshot() or self.build_snapshot()
        view = (view or "cockpit").strip("/").lower()
        if view in ("", "cockpit", "snapshot"):
            return snapshot
        if view == "cash":
            return {
                "snapshot_id": snapshot.get("snapshot_id"),
                "currency": snapshot.get("currency", "USD"),
                "cash": snapshot.get("cash", 0.0),
                "revenue": snapshot.get("revenue", 0.0),
                "expenses": snapshot.get("expenses", 0.0),
                "profit": snapshot.get("profit", 0.0),
                "forecast_next_30d": snapshot.get("forecast_next_30d", snapshot.get("forecast", 0.0)),
                "created_at": snapshot.get("created_at"),
            }
        if view == "decisions":
            return {
                "snapshot_id": snapshot["snapshot_id"],
                "decisions": snapshot.get("decisions", []),
                "open_decisions": snapshot.get("kpis", {}).get("open_decisions", 0),
            }
        if view == "autonomy":
            decisions = snapshot.get("decisions", [])
            return {
                "snapshot_id": snapshot["snapshot_id"],
                "open_decisions": snapshot.get("kpis", {}).get("open_decisions", 0),
                "decisions_requiring_owner": decisions,
                "controls": {
                    "spend_requires_owner": True,
                    "irreversible_actions_require_owner": True,
                    "human_takeover_available": True,
                },
            }
        raise KeyError(view)

    def latest_snapshot(self) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM owner_cockpit_snapshots WHERE tenant_id=? AND company_id=? "
                "ORDER BY created_at DESC LIMIT 1",
                (self.tenant_id, self.company_id),
            ).fetchone()
        if not row:
            return None
        snap = dict(row)
        snap["kpis"] = _loads(snap.pop("kpis_json", "{}"), {})
        snap["risks"] = _loads(snap.pop("risks_json", "[]"), [])
        snap["decisions"] = _loads(snap.pop("decisions_json", "[]"), [])
        return snap


__all__ = ["OwnerCockpit"]
