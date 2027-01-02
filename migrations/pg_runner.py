"""Ordered, idempotent, advisory-locked PostgreSQL migration runner.

Runs at ``api_server.py`` start-up (before serving requests) as the DB owner
role to apply all pending forward SQL files in ``migrations/pg/`` in deterministic
lexicographical order (full filename as ledger key, so duplicate numeric prefixes
like ``0002_*`` and ``0003_*`` are both tracked uniquely).

Concurrency & safety guarantees:
  * Serializes concurrent starts with a PostgreSQL session advisory lock.
  * Tracks applied migrations in ``schema_migrations_pg`` with SHA-256 checksums.
  * Skips ``*.down.sql`` rollback scripts.
  * Skips comment-only chunks so ``psycopg2`` never raises ``PGRES_EMPTY_QUERY``.
  * Skips ``CREATE EXTENSION pgcrypto`` / ``uuid-ossp`` when their UUID functions
    already exist (for non-superuser DB owners on PG 13+ / Neon).
  * Fails closed without crash-looping: returns ``status="SCHEMA_NOT_READY"``
    with the pending migration list and a sanitized error (never DSNs/secrets).
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import pathlib
import re
import time
from typing import Any, Dict, List, Optional

from migrations.migration_manager import split_sql_statements

logger = logging.getLogger("zonata.migrations.pg_runner")

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_PG_MIGRATIONS_DIR = REPO_ROOT / "migrations" / "pg"
DEFAULT_COMMON_MIGRATIONS_DIR = REPO_ROOT / "migrations" / "common"
LEDGER_TABLE = "schema_migrations_pg"
ADVISORY_LOCK_KEY = 7283910452189310421

# Legacy core tables defined in core/db.py (not in 0001_postgresql_full_schema.sql)
# that are referenced by 0005, 0024, and 0048 in dependency order.
_LEGACY_CORE_PREREQ_TABLES = (
    "organizations",
    "corporate_departments",
    "corporate_positions",
    "sop_definitions",
    "sop_versions",
    "employee_kras",
    "kpi_definitions",
)


def _extract_core_table_ddl(table_names: tuple[str, ...] = _LEGACY_CORE_PREREQ_TABLES) -> List[tuple[str, str]]:
    """Read authoritative CREATE TABLE IF NOT EXISTS DDL from core/db.py (single source of truth)."""
    db_src = (REPO_ROOT / "core" / "db.py").read_text(encoding="utf-8")
    out: List[tuple[str, str]] = []
    for tbl in table_names:
        m = re.search(rf"CREATE TABLE IF NOT EXISTS {re.escape(tbl)}\s*\(.*?\);", db_src, re.DOTALL)
        if m:
            out.append((tbl, m.group(0)))
    return out


def _ensure_prereqs_for_migration(cur: Any, mig_name: str) -> None:
    """Apply prerequisite base schemas missing from standalone migrations/pg/ on a fresh empty DB."""
    if mig_name in ("0005_workforce_architecture.sql", "0024_sop_executor.sql", "0048_step12_p5_ai_ceo_organisation.sql"):
        for tbl, ddl in _extract_core_table_ddl():
            cur.execute("SELECT to_regclass(%s)", (f"public.{tbl}",))
            row = cur.fetchone()
            if not row or not row[0]:
                cur.execute(ddl)
    if mig_name in ("0006_settings_v2_append_only.sql", "0007_settings_v2_tenant_keys.sql", "0046_step12_p3_settings_control_centre.sql"):
        cur.execute("SELECT to_regclass('public.settings_audit')")
        row = cur.fetchone()
        if not row or not row[0]:
            settings_base = DEFAULT_COMMON_MIGRATIONS_DIR / "0003_settings_v2_schema.sql"
            if settings_base.exists():
                for stmt in split_sql_statements(settings_base.read_text(encoding="utf-8"), dialect="postgresql"):
                    if _strip_comments_has_sql(stmt):
                        cur.execute(stmt)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS settings_schema_migrations (
                migration_id TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at DOUBLE PRECISION NOT NULL
            )
            """
        )

def _parse_cache_ttl(raw: Optional[str], default: float = 5.0) -> float:
    try:
        val = float((raw or "").strip() or default)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(val) or val < 0:
        return default
    return min(val, 60.0)


_LAST_RESULT: Optional[Dict[str, Any]] = None
_STATUS_CACHE: Optional[tuple[float, str, tuple[str, ...], Dict[str, Any]]] = None
_STATUS_CACHE_TTL_SEC = _parse_cache_ttl(os.environ.get("PG_MIGRATION_STATUS_CACHE_SEC"), 5.0)


def list_pg_migrations(migrations_dir: Optional[pathlib.Path] = None) -> List[pathlib.Path]:
    """Return sorted forward SQL migration files in ``migrations/pg/`` (excludes ``*.down.sql``)."""
    base = pathlib.Path(migrations_dir or DEFAULT_PG_MIGRATIONS_DIR)
    if not base.is_dir():
        return []
    return sorted(
        (p for p in base.glob("*.sql") if p.is_file() and not p.name.endswith(".down.sql")),
        key=lambda p: p.name,
    )


def _strip_comments_has_sql(stmt: str) -> bool:
    code = re.sub(r"/\*.*?\*/", "", stmt, flags=re.DOTALL)
    code = "\n".join(
        ln for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("--")
    ).strip()
    return bool(code)


def _sanitize_error(exc: BaseException) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    msg = re.sub(r"postgres(?:ql)?://\S+", "postgresql://[REDACTED]", msg, flags=re.I)
    msg = re.sub(r"password=\S+", "password=[REDACTED]", msg, flags=re.I)
    return msg[:240]


def _resolve_database_url(database_url: Optional[str] = None) -> str:
    if database_url:
        return database_url
    return (
        os.environ.get("DATABASE_URL_UNPOOLED")
        or os.environ.get("DATABASE_URL")
        or ""
    ).strip()


def _ensure_ledger_table(cur: Any) -> None:
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {LEDGER_TABLE} (
            migration_name TEXT PRIMARY KEY,
            checksum_sha256 TEXT NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            duration_ms INTEGER NOT NULL DEFAULT 0
        )
        """
    )


def _query_applied_names(cur: Any) -> Optional[List[str]]:
    cur.execute(
        "SELECT to_regclass(%s)",
        (f"public.{LEDGER_TABLE}",),
    )
    row = cur.fetchone()
    if not row or not row[0]:
        return None
    cur.execute(f"SELECT migration_name FROM {LEDGER_TABLE} ORDER BY migration_name")
    return [str(r[0]) for r in cur.fetchall()]


def _positive_int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _positive_float_env(name: str, default: Optional[float]) -> Optional[float]:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def apply_pending_migrations(
    database_url: Optional[str] = None,
    migrations_dir: Optional[pathlib.Path] = None,
    *,
    connect_timeout_sec: Optional[int] = None,
    lock_timeout_ms: Optional[int] = None,
    statement_timeout_ms: Optional[int] = None,
    deadline_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Acquire advisory lock, create ledger if needed, and apply pending PG migrations.

    Never raises on privilege/migration errors — returns a structured dict with
    ``status`` in ``{"OK", "SCHEMA_NOT_READY"}`` so the server can boot and expose
    honest readiness via ``/readyz``.
    """
    global _LAST_RESULT

    files = list_pg_migrations(migrations_dir)
    all_names = [p.name for p in files]
    dsn = _resolve_database_url(database_url)

    if not dsn:
        result: Dict[str, Any] = {
            "status": "OK",
            "dialect": "sqlite",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": [],
            "newly_applied": [],
        }
        _LAST_RESULT = result
        return result

    try:
        import psycopg2
    except Exception as exc:
        result = {
            "status": "SCHEMA_NOT_READY",
            "dialect": "postgresql",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": list(all_names),
            "newly_applied": [],
            "error": _sanitize_error(exc),
        }
        _LAST_RESULT = result
        return result

    conn = None
    lock_acquired = False
    newly_applied: List[str] = []
    applied_set: set[str] = set()
    error_msg: Optional[str] = None
    run_started = time.monotonic()
    c_timeout = connect_timeout_sec if connect_timeout_sec is not None else _positive_int_env("PG_MIGRATION_CONNECT_TIMEOUT_SEC", 10)
    l_timeout = lock_timeout_ms if lock_timeout_ms is not None else _positive_int_env("PG_MIGRATION_LOCK_TIMEOUT_MS", 15000)
    s_timeout = statement_timeout_ms if statement_timeout_ms is not None else _positive_int_env("PG_MIGRATION_STATEMENT_TIMEOUT_MS", 60000)
    deadline = deadline_sec if deadline_sec is not None else _positive_float_env("ZONATA_STARTUP_MIGRATION_TIMEOUT_SEC", None)

    try:
        conn = psycopg2.connect(dsn, connect_timeout=c_timeout)
        conn.autocommit = False
        cur = conn.cursor()
        cur.execute("SET lock_timeout = %s", (f"{int(l_timeout)}ms",))
        cur.execute("SET statement_timeout = %s", (f"{int(s_timeout)}ms",))
        conn.commit()

        # Acquire session-level advisory lock so concurrent startups serialize cleanly.
        cur.execute("SELECT pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        conn.commit()
        lock_acquired = True

        # Ensure ledger table exists (fails cleanly for non-owner roles).
        try:
            _ensure_ledger_table(cur)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            # Still inspect read-only so we report accurate applied_count if ledger already exists.
            existing = None
            try:
                existing = _query_applied_names(cur)
                conn.rollback()
            except Exception:
                conn.rollback()
            applied_set = set(existing or [])
            pending = [n for n in all_names if n not in applied_set]
            result = {
                "status": "OK" if not pending else "SCHEMA_NOT_READY",
                "dialect": "postgresql",
                "applied_count": len(applied_set),
                "total_count": len(all_names),
                "pending": pending,
                "newly_applied": [],
            }
            if pending:
                result["error"] = f"SCHEMA_NOT_READY: {_sanitize_error(exc)}"
            _LAST_RESULT = result
            return result

        cur.execute(f"SELECT migration_name FROM {LEDGER_TABLE}")
        applied_set = {str(r[0]) for r in cur.fetchall()}
        conn.commit()

        # Check core UUID functions once so non-superuser DB owners skip extension DDL safely.
        has_gen_uuid = False
        has_uuid_v4 = False
        try:
            cur.execute("SELECT to_regprocedure('gen_random_uuid()')")
            r1 = cur.fetchone()
            has_gen_uuid = bool(r1 and r1[0])
            cur.execute("SELECT to_regprocedure('uuid_generate_v4()')")
            r2 = cur.fetchone()
            has_uuid_v4 = bool(r2 and r2[0])
            conn.commit()
        except Exception:
            conn.rollback()

        for path in files:
            if path.name in applied_set:
                continue
            if deadline is not None:
                remaining_sec = deadline - (time.monotonic() - run_started)
                if remaining_sec <= 0:
                    error_msg = (
                        f"SCHEMA_NOT_READY: migration deadline exceeded ({deadline:.1f}s) "
                        f"before {path.name}; run release step 'python3 -m migrations.pg_runner'"
                    )
                    logger.warning("PG migration runner stopped at deadline: %s", error_msg)
                    break
                # Clamp per-statement and lock timeouts to remaining deadline so one file cannot overrun it.
                rem_ms = max(1000, int(remaining_sec * 1000))
                cur.execute("SET statement_timeout = %s", (f"{min(int(s_timeout), rem_ms)}ms",))
                cur.execute("SET lock_timeout = %s", (f"{min(int(l_timeout), rem_ms)}ms",))
                conn.commit()
            raw_bytes = path.read_bytes()
            checksum = hashlib.sha256(raw_bytes).hexdigest()
            sql_text = raw_bytes.decode("utf-8")
            stmts = split_sql_statements(sql_text, dialect="postgresql")
            t0 = time.monotonic()
            try:
                _ensure_prereqs_for_migration(cur, path.name)
                for stmt in stmts:
                    if not _strip_comments_has_sql(stmt):
                        continue
                    low = stmt.lower()
                    if has_gen_uuid and "create extension" in low and "pgcrypto" in low:
                        continue
                    if (has_uuid_v4 or has_gen_uuid) and "create extension" in low and "uuid-ossp" in low:
                        continue
                    cur.execute(stmt)
                duration_ms = int((time.monotonic() - t0) * 1000)
                cur.execute(
                    f"INSERT INTO {LEDGER_TABLE} (migration_name, checksum_sha256, duration_ms) "
                    "VALUES (%s, %s, %s) ON CONFLICT (migration_name) DO NOTHING",
                    (path.name, checksum, duration_ms),
                )
                conn.commit()
                applied_set.add(path.name)
                newly_applied.append(path.name)
            except Exception as exc:
                conn.rollback()
                error_msg = f"SCHEMA_NOT_READY: {path.name}: {_sanitize_error(exc)}"
                logger.warning("PG migration failed: %s", error_msg)
                break

    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        error_msg = f"SCHEMA_NOT_READY: {_sanitize_error(exc)}"
        logger.warning("PG migration runner failed: %s", error_msg)
    finally:
        if conn is not None:
            if lock_acquired:
                try:
                    with conn.cursor() as ucur:
                        ucur.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))
                    conn.commit()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
            try:
                conn.close()
            except Exception:
                pass

    pending = [n for n in all_names if n not in applied_set]
    status = "OK" if (not pending and not error_msg) else "SCHEMA_NOT_READY"
    result = {
        "status": status,
        "dialect": "postgresql",
        "applied_count": len(applied_set),
        "total_count": len(all_names),
        "pending": pending,
        "newly_applied": newly_applied,
    }
    if error_msg:
        result["error"] = error_msg
    _LAST_RESULT = result
    global _STATUS_CACHE
    _STATUS_CACHE = None
    return result


def get_migration_status(
    database_url: Optional[str] = None,
    migrations_dir: Optional[pathlib.Path] = None,
) -> Dict[str, Any]:
    """Read-only migration status check for ``/readyz`` (never runs DDL, never leaks secrets)."""
    from core.db import DatabaseDialect, db

    files = list_pg_migrations(migrations_dir)
    all_names = [p.name for p in files]

    if not database_url and db.dialect != DatabaseDialect.POSTGRESQL:
        return {
            "status": "OK",
            "dialect": "sqlite",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": [],
        }

    dsn = _resolve_database_url(database_url)
    if not dsn:
        return {
            "status": "SCHEMA_NOT_READY",
            "dialect": "postgresql",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": list(all_names),
            "error": "SCHEMA_NOT_READY: DATABASE_URL not configured",
        }

    global _STATUS_CACHE
    names_key = tuple(all_names)
    eff_ttl = _parse_cache_ttl(str(_STATUS_CACHE_TTL_SEC), 0.0)
    use_cache = (database_url is None and migrations_dir is None and eff_ttl > 0)
    if use_cache and _STATUS_CACHE is not None:
        cached_at, cached_dsn, cached_names, cached_out = _STATUS_CACHE
        if (
            cached_dsn == dsn
            and cached_names == names_key
            and (time.monotonic() - cached_at) < eff_ttl
            and cached_out.get("status") == "OK"
        ):
            return {**cached_out, "pending": list(cached_out.get("pending") or [])}

    applied: Optional[List[str]] = None
    try:
        if database_url is None and db.dialect == DatabaseDialect.POSTGRESQL:
            # Prefer pooled connection so /readyz does not open a raw TCP/TLS session every probe.
            with db.get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = '5000ms'")
                    applied = _query_applied_names(cur)
        else:
            import psycopg2

            probe_timeout = min(_positive_int_env("PG_MIGRATION_CONNECT_TIMEOUT_SEC", 5), 5)
            conn = psycopg2.connect(dsn, connect_timeout=probe_timeout)
            try:
                with conn.cursor() as cur:
                    cur.execute("SET statement_timeout = '5000ms'")
                    applied = _query_applied_names(cur)
            finally:
                conn.close()
    except Exception as exc:
        return {
            "status": "SCHEMA_NOT_READY",
            "dialect": "postgresql",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": list(all_names),
            "error": f"SCHEMA_NOT_READY: {_sanitize_error(exc)}",
        }

    if applied is None:
        return {
            "status": "SCHEMA_NOT_READY",
            "dialect": "postgresql",
            "applied_count": 0,
            "total_count": len(all_names),
            "pending": list(all_names),
            "error": f"SCHEMA_NOT_READY: ledger table {LEDGER_TABLE} missing",
        }

    applied_set = set(applied)
    pending = [n for n in all_names if n not in applied_set]
    status = "OK" if not pending else "SCHEMA_NOT_READY"
    out: Dict[str, Any] = {
        "status": status,
        "dialect": "postgresql",
        "applied_count": len(applied_set),
        "total_count": len(all_names),
        "pending": pending,
    }
    if pending and _LAST_RESULT and _LAST_RESULT.get("error"):
        out["error"] = _LAST_RESULT["error"]
    if use_cache and status == "OK":
        _STATUS_CACHE = (time.monotonic(), dsn, names_key, {**out, "pending": list(out["pending"])})
    return {**out, "pending": list(out["pending"])}


if __name__ == "__main__":
    import json

    res = apply_pending_migrations()
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res.get("status") == "OK" else 1)
