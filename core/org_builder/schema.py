"""Idempotent schema ensurer for Prompt 05 (SQLite & PostgreSQL 16 compatible).

Matches migrations/common/0048_step12_p5_ai_ceo_organisation.sql and
migrations/pg/0048_step12_p5_ai_ceo_organisation.sql. On PostgreSQL 16 where
tables are already migrated by CI, skips DDL so non-owner roles never hit
permission errors.
"""

from __future__ import annotations

import threading
from typing import Set

from core.db import DatabaseDialect, db

_LOCK = threading.Lock()
_ENSURED: Set[str] = set()

_P5_TABLES = (
    "company_org_blueprints",
    "company_regulatory_items",
    "corporate_workflow_runs",
    "org_capability_gaps",
    "training_programmes",
    "training_enrollments",
    "org_cadence_runs",
    "org_evolution_events",
)


def _sqlite_add_column(conn, table: str, column: str, ddl: str) -> None:
    try:
        cols = {
            (r["name"] if hasattr(r, "keys") else r[1])
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if cols and column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
    except Exception:
        pass


def ensure_org_builder_schema() -> None:
    """Ensure all Prompt 05 tables and additive columns exist."""
    db_key = f"{db.dialect}:{getattr(db, 'db_path', '')}"
    if db_key in _ENSURED:
        return
    with _LOCK:
        if db_key in _ENSURED:
            return
        with db.get_connection() as conn:
            if db.dialect == DatabaseDialect.POSTGRESQL:
                if db.pg_tables_ready(conn, *_P5_TABLES):
                    _ENSURED.add(db_key)
                    return
                # Fallback DDL only if running as schema owner in an unmigrated PG test DB
                ddl_statements = [
                    "ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS formula TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS owner_employee_id TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS is_tailored INTEGER NOT NULL DEFAULT 1",
                    "ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS last_measured_value DOUBLE PRECISION",
                    "ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS last_measured_at DOUBLE PRECISION",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS human_required INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS spending_limit_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS escalation_path TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS allowed_tools_json TEXT NOT NULL DEFAULT '[]'",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS training_programme_id TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS review_schedule TEXT NOT NULL DEFAULT 'MONTHLY'",
                ]
                for stmt in ddl_statements:
                    try:
                        conn.execute(stmt)
                    except Exception:
                        pass
                conn.commit()
                _ENSURED.add(db_key)
                return

            # SQLite additive columns on existing tables
            _sqlite_add_column(conn, "kpi_definitions", "formula", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "kpi_definitions", "owner_employee_id", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "kpi_definitions", "is_tailored", "INTEGER NOT NULL DEFAULT 1")
            _sqlite_add_column(conn, "kpi_definitions", "last_measured_value", "REAL")
            _sqlite_add_column(conn, "kpi_definitions", "last_measured_at", "REAL")

            _sqlite_add_column(conn, "corporate_positions", "human_required", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column(conn, "corporate_positions", "spending_limit_usd", "REAL NOT NULL DEFAULT 0.0")
            _sqlite_add_column(conn, "corporate_positions", "escalation_path", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "corporate_positions", "allowed_tools_json", "TEXT NOT NULL DEFAULT '[]'")
            _sqlite_add_column(conn, "corporate_positions", "training_programme_id", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "corporate_positions", "review_schedule", "TEXT NOT NULL DEFAULT 'MONTHLY'")

            # Create new Prompt 05 tables from canonical migration file
            import pathlib

            mig = (
                pathlib.Path(__file__).resolve().parents[2]
                / "migrations"
                / "common"
                / "0048_step12_p5_ai_ceo_organisation.sql"
            )
            if mig.exists():
                conn.executescript(mig.read_text(encoding="utf-8"))

            # Additive columns for Prompt 05 final remediation (Blockers 2, 3, 4, 5)
            _sqlite_add_column(conn, "company_regulatory_items", "verification_status", "TEXT NOT NULL DEFAULT 'UNVERIFIED_SOURCE'")
            _sqlite_add_column(conn, "company_regulatory_items", "last_fetch_status", "INTEGER")
            _sqlite_add_column(conn, "company_regulatory_items", "last_fetched_at", "REAL")
            _sqlite_add_column(conn, "company_regulatory_items", "source_note", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "company_regulatory_items", "version", "INTEGER NOT NULL DEFAULT 1")
            _sqlite_add_column(conn, "company_regulatory_items", "is_active", "INTEGER NOT NULL DEFAULT 1")

            _sqlite_add_column(conn, "company_org_blueprints", "build_status", "TEXT NOT NULL DEFAULT 'NO_MODEL'")
            _sqlite_add_column(conn, "company_org_blueprints", "tailored", "INTEGER NOT NULL DEFAULT 0")
            _sqlite_add_column(conn, "company_org_blueprints", "tailor_queue_id", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "company_org_blueprints", "tailor_error", "TEXT NOT NULL DEFAULT ''")
            _sqlite_add_column(conn, "company_org_blueprints", "proposed_departments_json", "TEXT NOT NULL DEFAULT '[]'")

            _sqlite_add_column(conn, "org_evolution_events", "approval_id", "TEXT NOT NULL DEFAULT ''")
            conn.commit()
        _ENSURED.add(db_key)
