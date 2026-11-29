"""
Thread-Safe Spend Budget Guard (OpenCode Step 2C, Rule 20)
Atomic reserve-then-settle spend management with concurrency serialization.
"""

import threading
import logging
import time
from typing import Dict, Any, Optional

from core.db import db, tenant_scoped

logger = logging.getLogger("zonata.authority.budget_guard")


class SpendBudgetGuard:
    """Manages spend budget reservations with strict concurrency locking and zero float arithmetic."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ensure_table()

    def _ensure_table(self, conn=None):
        """Bootstrap SQLite test/embedded databases only (PG uses migrations 0036)."""
        if db.is_postgresql():
            return
        sql = """
            CREATE TABLE IF NOT EXISTS company_spend_budgets (
                budget_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL,
                category TEXT NOT NULL,
                allocated_minor_units INTEGER NOT NULL,
                spent_minor_units INTEGER NOT NULL DEFAULT 0,
                reserved_minor_units INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(tenant_id, company_id, category)
            )
        """
        if conn is not None:
            cur = conn.cursor()
            cur.execute(sql)
            if hasattr(conn, "commit"):
                try:
                    conn.commit()
                except Exception:
                    pass
            return

        with db.get_connection() as c:
            cur = c.cursor()
            cur.execute(sql)
            c.commit()

    @tenant_scoped
    def set_budget(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        allocated_minor_units: int,
    ) -> Dict[str, Any]:
        """Sets or initializes a category spend budget in integer minor units."""
        now = time.time()
        budget_id = f"bg_{tenant_id}_{company_id}_{category}"
        with self._lock:
            with db.get_connection() as conn:
                self._ensure_table(conn)
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO company_spend_budgets (
                        budget_id, tenant_id, company_id, category, allocated_minor_units,
                        spent_minor_units, reserved_minor_units, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?)
                    ON CONFLICT (tenant_id, company_id, category) DO UPDATE SET
                        allocated_minor_units = EXCLUDED.allocated_minor_units,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (budget_id, tenant_id, company_id, category, allocated_minor_units, now, now),
                )
                conn.commit()

        return {
            "budget_id": budget_id,
            "tenant_id": tenant_id,
            "company_id": company_id,
            "category": category,
            "allocated_minor_units": allocated_minor_units,
        }

    @tenant_scoped
    def check_available(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        amount_minor_units: int,
    ) -> bool:
        """Read-only availability check. Never reserves or spends."""
        if amount_minor_units <= 0:
            return True
        with db.get_connection() as conn:
            self._ensure_table(conn)
            cur = conn.cursor()
            cur.execute(
                """
                SELECT allocated_minor_units, spent_minor_units, reserved_minor_units
                FROM company_spend_budgets
                WHERE tenant_id = ? AND company_id = ? AND category = ?
                """,
                (tenant_id, company_id, category),
            )
            row = cur.fetchone()
        if not row:
            return False
        allocated, spent, reserved = row
        return (allocated - spent - reserved) >= amount_minor_units

    @tenant_scoped
    def reserve(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        amount_minor_units: int,
    ) -> bool:
        """Atomically reserves budget. Must be settled or released later."""
        if amount_minor_units <= 0:
            return True

        with self._lock:
            with db.get_connection() as conn:
                self._ensure_table(conn)
                cur = conn.cursor()
                lock_clause = " FOR UPDATE" if db.is_postgresql() else ""
                cur.execute(
                    f"""
                    SELECT allocated_minor_units, spent_minor_units, reserved_minor_units
                    FROM company_spend_budgets
                    WHERE tenant_id = ? AND company_id = ? AND category = ?{lock_clause}
                    """,
                    (tenant_id, company_id, category),
                )
                row = cur.fetchone()
                if not row:
                    return False

                allocated, spent, reserved = row
                if (allocated - spent - reserved) < amount_minor_units:
                    return False

                now = time.time()
                cur.execute(
                    """
                    UPDATE company_spend_budgets
                    SET reserved_minor_units = reserved_minor_units + ?, updated_at = ?
                    WHERE tenant_id = ? AND company_id = ? AND category = ?
                      AND (allocated_minor_units - spent_minor_units - reserved_minor_units) >= ?
                    """,
                    (amount_minor_units, now, tenant_id, company_id, category, amount_minor_units),
                )
                conn.commit()
                return cur.rowcount > 0

    @tenant_scoped
    def settle(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        amount_minor_units: int,
    ) -> bool:
        """Converts a prior reservation into spent budget."""
        if amount_minor_units <= 0:
            return True

        with self._lock:
            with db.get_connection() as conn:
                self._ensure_table(conn)
                cur = conn.cursor()
                now = time.time()
                cur.execute(
                    """
                    UPDATE company_spend_budgets
                    SET reserved_minor_units = reserved_minor_units - ?,
                        spent_minor_units = spent_minor_units + ?,
                        updated_at = ?
                    WHERE tenant_id = ? AND company_id = ? AND category = ?
                      AND reserved_minor_units >= ?
                    """,
                    (
                        amount_minor_units, amount_minor_units, now,
                        tenant_id, company_id, category, amount_minor_units,
                    ),
                )
                conn.commit()
                return cur.rowcount > 0

    @tenant_scoped
    def release(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        amount_minor_units: int,
    ) -> bool:
        """Releases an unused reservation after a failed or aborted action."""
        if amount_minor_units <= 0:
            return True

        with self._lock:
            with db.get_connection() as conn:
                self._ensure_table(conn)
                cur = conn.cursor()
                now = time.time()
                cur.execute(
                    """
                    UPDATE company_spend_budgets
                    SET reserved_minor_units = reserved_minor_units - ?, updated_at = ?
                    WHERE tenant_id = ? AND company_id = ? AND category = ?
                      AND reserved_minor_units >= ?
                    """,
                    (
                        amount_minor_units, now,
                        tenant_id, company_id, category, amount_minor_units,
                    ),
                )
                conn.commit()
                return cur.rowcount > 0

    @tenant_scoped
    def reserve_and_spend(
        self,
        tenant_id: str,
        company_id: str,
        category: str,
        amount_minor_units: int,
    ) -> bool:
        """Immediate-spend compatibility helper backed by reserve() + settle()."""
        if not self.reserve(tenant_id, company_id, category, amount_minor_units):
            return False
        if amount_minor_units <= 0:
            return True
        return self.settle(tenant_id, company_id, category, amount_minor_units)


spend_budget_guard = SpendBudgetGuard()
