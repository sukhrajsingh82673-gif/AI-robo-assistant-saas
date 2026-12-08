"""One-login-one-company tenancy (owner decision D1).

The company is the tenant. A login may own exactly one company. Legacy accounts
that already own several keep their data: the oldest is marked primary, further
creates are refused, and the migration can be rolled back.

The marker lives in its own table so no destructive change is made to
``companies``.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from core.db import db, tenant_scope as db_tenant_scope

PRIMARY_TABLE = "tenant_primary_company"
LOCKS_TABLE = "tenant_company_locks"


def _rows(conn, sql: str, params: tuple = ()) -> List[Any]:
    return list(conn.execute(sql, params).fetchall())


def ensure_primary_table(conn) -> None:
    if db.is_postgresql() and db.pg_tables_ready(conn, PRIMARY_TABLE, LOCKS_TABLE):
        return
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {PRIMARY_TABLE} (
            tenant_id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            set_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {LOCKS_TABLE} (
            tenant_id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL UNIQUE,
            created_at REAL NOT NULL
        )
        """
    )


def acquire_company_lock(conn, tenant_id: str, company_id: str) -> None:
    """Atomically claim the DB-level single-company lock for ``tenant_id``.

    Raises a database integrity error if another concurrent transaction
    already claimed an active company for the tenant.
    """
    with db_tenant_scope(tenant_id):
        ensure_primary_table(conn)
        # Release stale locks tied strictly to retired/deleted companies before acquiring.
        conn.execute(
            f"DELETE FROM {LOCKS_TABLE} WHERE tenant_id = ? AND company_id IN "
            f"(SELECT company_id FROM companies WHERE tenant_id = ? AND status = 'DELETED')",
            (tenant_id, tenant_id),
        )
        now = time.time()
        conn.execute(
            f"INSERT INTO {LOCKS_TABLE} (tenant_id, company_id, created_at) VALUES (?, ?, ?)",
            (tenant_id, company_id, now),
        )
        conn.execute(
            f"INSERT INTO {PRIMARY_TABLE} (tenant_id, company_id, set_at) VALUES (?, ?, ?) "
            f"ON CONFLICT (tenant_id) DO UPDATE SET company_id = EXCLUDED.company_id",
            (tenant_id, company_id, now),
        )


def release_company_lock(conn, tenant_id: str, company_id: str) -> None:
    """Release lock when a company is permanently deleted."""
    with db_tenant_scope(tenant_id):
        ensure_primary_table(conn)
        conn.execute(f"DELETE FROM {LOCKS_TABLE} WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))
        conn.execute(f"DELETE FROM {PRIMARY_TABLE} WHERE tenant_id = ? AND company_id = ?", (tenant_id, company_id))


def ensure_primary_company(conn, tenant_id: str) -> Optional[str]:
    """Mark the oldest live company as primary if the tenant has none marked.

    Idempotent. Returns the primary company id, or ``None`` when the tenant has
    no live company.
    """
    with db_tenant_scope(tenant_id):
        ensure_primary_table(conn)
        live = _rows(
            conn,
            "SELECT company_id, name FROM companies "
            "WHERE tenant_id = ? AND status <> 'DELETED' ORDER BY created_at ASC",
            (tenant_id,),
        )
        if not live:
            return None
        existing = _rows(conn, f"SELECT company_id FROM {PRIMARY_TABLE} WHERE tenant_id = ?", (tenant_id,))
        if existing:
            return existing[0]["company_id"]
        company_id = live[0]["company_id"]
        conn.execute(
            f"INSERT INTO {PRIMARY_TABLE} (tenant_id, company_id, set_at) VALUES (?, ?, ?) "
            f"ON CONFLICT (tenant_id) DO NOTHING",
            (tenant_id, company_id, time.time()),
        )
        return company_id


def company_state(conn, tenant_id: str) -> Dict[str, Any]:
    """Return count, primary id and the live companies for the tenant."""
    with db_tenant_scope(tenant_id):
        ensure_primary_company(conn, tenant_id)
        live = _rows(
            conn,
            "SELECT company_id, name, company_type, status, created_at FROM companies "
            "WHERE tenant_id = ? AND status <> 'DELETED' ORDER BY created_at ASC",
            (tenant_id,),
        )
        primary = _rows(conn, f"SELECT company_id FROM {PRIMARY_TABLE} WHERE tenant_id = ?", (tenant_id,))
        primary_id = primary[0]["company_id"] if primary else (live[0]["company_id"] if live else None)
        companies = []
        for row in live:
            item = dict(row)
            item["is_primary"] = item["company_id"] == primary_id
            companies.append(item)
        return {
            "count": len(live),
            "primary_company_id": primary_id,
            "can_create_company": len(live) == 0,
            "companies": companies,
        }


def rollback_primary(conn, tenant_id: str) -> None:
    """Rollback for the migration: drop this tenant's primary marker."""
    ensure_primary_table(conn)
    conn.execute(f"DELETE FROM {PRIMARY_TABLE} WHERE tenant_id = ?", (tenant_id,))
