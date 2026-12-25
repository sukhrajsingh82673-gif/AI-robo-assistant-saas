"""Idempotent schema bootstrap for Settings V2.

The settings tables live in migration files so that a fresh database, the
migration runner, and the Phase 1 dry-run tool all converge on exactly the same
definition.  This helper applies only the settings migration files and records
their checksums in ``settings_schema_migrations``; it never touches the general
``schema_migrations`` table, whose version numbers are shared with unrelated
migrations.

Importing this module is side-effect free.
"""

from __future__ import annotations

import hashlib
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from migrations.migration_manager import split_sql_statements

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MIGRATIONS_ROOT = os.path.join(_REPO_ROOT, "migrations")

COMMON_SCHEMA_FILE = os.path.join("common", "0003_settings_v2_schema.sql")
SQLITE_APPEND_ONLY_FILE = os.path.join("sqlite", "0004_settings_v2_append_only.sql")
SQLITE_TENANT_KEYS_FILE = os.path.join("sqlite", "0005_settings_v2_tenant_keys.sql")
PG_APPEND_ONLY_FILE = os.path.join("pg", "0006_settings_v2_append_only.sql")
PG_TENANT_KEYS_FILE = os.path.join("pg", "0007_settings_v2_tenant_keys.sql")

SCHEMA_MIGRATIONS_TABLE = "settings_schema_migrations"

# Tables the rest of Settings V2 is allowed to assume exist.
REQUIRED_TABLES: Tuple[str, ...] = (
    "settings_values",
    "settings_audit",
    "secrets",
    "settings_presets",
    "roles",
    "permissions",
    "role_permissions",
    "user_company_roles",
    "settings_approvals",
    "settings_environments",
    "settings_revision",
)

_DIALECT_ALIASES = {
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "pg": "postgresql",
}


def normalize_dialect(dialect: Optional[str]) -> str:
    value = str(dialect or "sqlite").strip().lower()
    if value not in _DIALECT_ALIASES:
        raise ValueError(f"Unsupported settings schema dialect: {dialect!r}")
    return _DIALECT_ALIASES[value]


def schema_files(dialect: Optional[str] = "sqlite") -> List[Tuple[str, str]]:
    """Return ``(migration_id, absolute_path)`` pairs in apply order."""
    normalized = normalize_dialect(dialect)
    append_only = SQLITE_APPEND_ONLY_FILE if normalized == "sqlite" else PG_APPEND_ONLY_FILE
    tenant_keys = SQLITE_TENANT_KEYS_FILE if normalized == "sqlite" else PG_TENANT_KEYS_FILE
    return [
        (COMMON_SCHEMA_FILE.replace(os.sep, "/"), os.path.join(MIGRATIONS_ROOT, COMMON_SCHEMA_FILE)),
        (append_only.replace(os.sep, "/"), os.path.join(MIGRATIONS_ROOT, append_only)),
        (tenant_keys.replace(os.sep, "/"), os.path.join(MIGRATIONS_ROOT, tenant_keys)),
    ]


def _checksum(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(8192)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _applied_migrations(conn: Any) -> Dict[str, str]:
    rows = conn.execute(
        f"SELECT migration_id, checksum FROM {SCHEMA_MIGRATIONS_TABLE}"
    ).fetchall()
    return {str(row[0]): str(row[1]) for row in rows}


def _required_tables_present(conn: Any, dialect: str) -> bool:
    try:
        if normalize_dialect(dialect) == "sqlite":
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            present = {str(row[0]) for row in rows}
        else:
            rows = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public'"
            ).fetchall()
            present = {str(row[0]) for row in rows}
    except Exception:
        return False
    return all(table in present for table in REQUIRED_TABLES)


def ensure_schema(
    conn: Any,
    dialect: Optional[str] = "sqlite",
    commit: bool = True,
) -> Dict[str, Any]:
    """Create every Settings V2 table if it is missing.

    ``conn`` may be a ``sqlite3.Connection`` or the project's PostgreSQL
    connection wrapper; both expose ``execute``, ``commit`` and ``rollback``.
    Applying the same files twice is safe.  A changed checksum raises instead of
    silently drifting, so a modified migration cannot be applied to an already
    migrated database unnoticed.
    """
    normalized = normalize_dialect(dialect)
    result: Dict[str, Any] = {
        "dialect": normalized,
        "applied": [],
        "skipped": [],
        "statement_counts": {},
    }
    if normalized.startswith("postgres") and _required_tables_present(conn, normalized):
        try:
            extra = conn.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = current_schema() "
                "AND table_name IN ('llm_usage_ledger', 'settings_user_migration_state')"
            ).fetchone()
            if extra and int(extra[0]) >= 2:
                result["skipped"].append("already-present")
                return result
        except Exception:
            pass

    files = schema_files(normalized)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA_MIGRATIONS_TABLE} (
            migration_id TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            applied_at REAL NOT NULL
        )
        """
    )

    applied = _applied_migrations(conn)
    try:
        for migration_id, path in files:
            if not os.path.exists(path):
                raise FileNotFoundError(f"Settings migration not found: {path}")
            checksum = _checksum(path)
            existing = applied.get(migration_id)
            if existing is not None:
                if existing != checksum:
                    raise RuntimeError(
                        f"Settings migration checksum mismatch for {migration_id}: "
                        f"database has {existing}, file has {checksum}. "
                        "Create a new migration instead of editing an applied one."
                    )
                result["skipped"].append(migration_id)
                continue

            with open(path, "r", encoding="utf-8") as handle:
                sql_content = handle.read()
            statements = split_sql_statements(sql_content, dialect=normalized)
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                f"INSERT INTO {SCHEMA_MIGRATIONS_TABLE} (migration_id, checksum, applied_at) "
                "VALUES (?, ?, ?)",
                (migration_id, checksum, time.time()),
            )
            if commit:
                conn.commit()
            result["applied"].append(migration_id)
            result["statement_counts"][migration_id] = len(statements)

        # Prompt 03 / 03b additive tables & forced RLS
        if normalized == "postgresql":
            p3_pg_path = os.path.join(MIGRATIONS_ROOT, "pg", "0046_step12_p3_settings_control_centre.sql")
            p3_path = p3_pg_path if os.path.exists(p3_pg_path) else os.path.join(
                MIGRATIONS_ROOT, "common", "0046_step12_p3_settings_control_centre.sql"
            )
            already = False
            try:
                chk = conn.execute(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_schema = current_schema() "
                    "AND table_name IN ('llm_usage_ledger', 'settings_user_migration_state')"
                ).fetchone()
                already = bool(chk and int(chk[0]) >= 2)
            except Exception:
                already = False
            if not already and os.path.exists(p3_path):
                with open(p3_path, "r", encoding="utf-8") as p3_handle:
                    p3_stmts = split_sql_statements(p3_handle.read(), dialect=normalized)
                for stmt in p3_stmts:
                    conn.execute(stmt)
                if commit:
                    conn.commit()
        else:
            p3_path = os.path.join(MIGRATIONS_ROOT, "common", "0046_step12_p3_settings_control_centre.sql")
            if os.path.exists(p3_path):
                with open(p3_path, "r", encoding="utf-8") as p3_handle:
                    p3_stmts = split_sql_statements(p3_handle.read(), dialect=normalized)
                for stmt in p3_stmts:
                    conn.execute(stmt)
                if commit:
                    conn.commit()

        # Prompt 04 additive tables & thinking columns
        if normalized == "postgresql":
            p4_pg_path = os.path.join(MIGRATIONS_ROOT, "pg", "0047_step12_p4_llm_gateway.sql")
            already_p4 = False
            try:
                chk4 = conn.execute(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_schema = current_schema() "
                    "AND table_name IN ('llm_model_catalogue', 'llm_deferred_queue', 'llm_model_eval_scores')"
                ).fetchone()
                already_p4 = bool(chk4 and int(chk4[0]) >= 3)
            except Exception:
                already_p4 = False
            if not already_p4 and os.path.exists(p4_pg_path):
                with open(p4_pg_path, "r", encoding="utf-8") as p4_handle:
                    for stmt in split_sql_statements(p4_handle.read(), dialect=normalized):
                        conn.execute(stmt)
                if commit:
                    conn.commit()
        else:
            p4_path = os.path.join(MIGRATIONS_ROOT, "common", "0047_step12_p4_llm_gateway.sql")
            if os.path.exists(p4_path):
                with open(p4_path, "r", encoding="utf-8") as p4_handle:
                    for stmt in split_sql_statements(p4_handle.read(), dialect=normalized):
                        conn.execute(stmt)
            for tbl_upgrade in ("llm_model_catalogue", "llm_rate_limit_windows"):
                tcols = {
                    str(r[1])
                    for r in conn.execute(f"PRAGMA table_info({tbl_upgrade})").fetchall()
                }
                if tcols and "tenant_id" not in tcols:
                    conn.execute(
                        f"ALTER TABLE {tbl_upgrade} ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'tnt_primary'"
                    )
            cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(llm_usage_ledger)").fetchall()
            }
            for col_name, col_ddl in (
                ("thinking_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("thinking_budget", "INTEGER NOT NULL DEFAULT 0"),
                ("reasoning_effort", "TEXT DEFAULT ''"),
                ("queue_id", "TEXT DEFAULT ''"),
            ):
                if col_name not in cols:
                    conn.execute(f"ALTER TABLE llm_usage_ledger ADD COLUMN {col_name} {col_ddl}")
            if commit:
                conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise

    return result


def verify_schema(conn: Any, dialect: Optional[str] = "sqlite") -> Dict[str, Any]:
    """Check that every required table exists.  Read-only."""
    normalized = normalize_dialect(dialect)
    if normalized == "sqlite":
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        present = {str(row[0]) for row in rows}
    else:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
        present = {str(row[0]) for row in rows}
    missing = [table for table in REQUIRED_TABLES if table not in present]
    return {
        "dialect": normalized,
        "ok": not missing,
        "missing": missing,
        "required": list(REQUIRED_TABLES),
    }
