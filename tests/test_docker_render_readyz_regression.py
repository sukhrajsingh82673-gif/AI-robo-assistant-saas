"""Regression tests for Render/Docker /readyz stability & pool-leak fixes (LOCAL)."""

from __future__ import annotations

import pathlib
import sys
import threading
import time
from unittest.mock import MagicMock, patch

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class _TrackingConn:
    def __init__(self, scalar_val=1):
        self.scalar_val = scalar_val
        self.entered = 0
        self.exited = 0
        self.closed = False

    def __enter__(self):
        self.entered += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.exited += 1
        self.closed = True
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        return self

    def fetchone(self):
        return (self.scalar_val,)

    def fetchall(self):
        return [(self.scalar_val,)]


def test_capability_probes_always_close_db_connections():
    """probe_database, probe_workflow_engine, and probe_mcp must exit context manager on every call."""
    from core import capability_probe as cp
    from core.db import db

    tracked = []

    def _fake_get_conn():
        c = _TrackingConn(1)
        tracked.append(c)
        return c

    with patch.object(db, "get_connection", side_effect=_fake_get_conn), \
         patch.object(db, "get_dialect", return_value="sqlite"), \
         patch("core.outbox.TransactionalOutbox", MagicMock()):
        for _ in range(12):
            cp.probe_database()
            cp.probe_workflow_engine()
            cp.probe_mcp()

    assert len(tracked) == 36
    assert all(c.entered == 1 and c.exited == 1 and c.closed for c in tracked)


def test_postgres_cursor_wrapper_supports_context_manager():
    """PostgresCursorWrapper must support `with conn.cursor() as cur:` and close raw cursor."""
    from core.db import PostgresCursorWrapper

    raw_cur = MagicMock()
    cur = PostgresCursorWrapper(raw_cur)
    with cur as ctx_cur:
        assert ctx_cur is cur
    raw_cur.close.assert_called_once()


def test_postgres_connection_wrapper_del_lock_free_under_gc():
    """__del__ must NOT deadlock when another thread holds pool._cond; pool drains on return/checkout."""
    from core.db import PostgresConnectionPool, PostgresConnectionWrapper

    pool = PostgresConnectionPool(MagicMock(), min_size=1, max_size=2, timeout=1.0)
    raw = MagicMock()
    pool._checked_out.add(raw)
    pool._total_count = 1
    wrapper = PostgresConnectionWrapper(raw, pool=pool)

    entered_del = threading.Event()
    finished_del = threading.Event()

    def _run_del():
        entered_del.set()
        wrapper.__del__()
        finished_del.set()

    with pool._cond:
        t = threading.Thread(target=_run_del, daemon=True)
        t.start()
        assert entered_del.wait(timeout=1.0)
        # Must finish immediately even while pool._cond is held!
        assert finished_del.wait(timeout=1.0), "__del__ deadlocked waiting for pool._cond!"
        pool._drain_leaked_connections()
        assert raw not in pool._checked_out
        assert len(pool._idle_connections) == 1
    t.join(timeout=1.0)


def test_dbos_engine_strips_whitespace_unpooled_url_and_sanitizes_errors(monkeypatch):
    """Whitespace DATABASE_URL_UNPOOLED must not shadow valid DATABASE_URL; DSN creds redacted."""
    from core.work.dbos_engine import DBOSWorkflowEngine, _sanitize_dsn_error

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-pooler.example/db")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "   ")
    eng = DBOSWorkflowEngine()
    assert eng.database_url == "postgresql://u:p@ep-pooler.example/db"

    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://u:p@ep-direct.example/db")
    eng2 = DBOSWorkflowEngine()
    assert eng2.database_url == "postgresql://u:p@ep-direct.example/db"

    san = _sanitize_dsn_error(RuntimeError("failed postgresql+psycopg://alice:SuperSecret@db.host:5432/prod"))
    assert "SuperSecret" not in san and "***:***" in san


def test_pg_runner_status_cache_safety_and_real_cursor_wrapper(monkeypatch):
    """get_migration_status() handles real PostgresCursorWrapper, copies pending, keys by dsn, never caches errors."""
    from core.db import DatabaseDialect, PostgresCursorWrapper, db
    from migrations import pg_runner

    assert pg_runner._parse_cache_ttl("abc", 5.0) == 5.0
    assert pg_runner._parse_cache_ttl("inf", 5.0) == 5.0
    assert pg_runner._parse_cache_ttl("-2", 5.0) == 5.0
    assert pg_runner._parse_cache_ttl("10", 5.0) == 10.0

    monkeypatch.setattr(pg_runner, "_STATUS_CACHE", None)
    monkeypatch.setattr(pg_runner, "_STATUS_CACHE_TTL_SEC", 30.0)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/test")
    monkeypatch.setattr(db, "dialect", DatabaseDialect.POSTGRESQL)

    all_migs = [p.name for p in pg_runner.list_pg_migrations()]
    call_count = {"n": 0}

    def _ok_conn():
        call_count["n"] += 1
        c = MagicMock()
        c.__enter__ = lambda s: s
        c.__exit__ = lambda s, *a: False
        raw_cur = MagicMock()
        raw_cur.description = [("migration_name",)]
        raw_cur.fetchone.return_value = ("public.schema_migrations_pg",)
        raw_cur.fetchall.return_value = [(name,) for name in all_migs]
        # Real PostgresCursorWrapper (catches missing __enter__/__exit__ bugs!)
        c.cursor.return_value = PostgresCursorWrapper(raw_cur)
        return c

    with patch.object(db, "get_connection", side_effect=_ok_conn):
        r1 = pg_runner.get_migration_status()
        # Mutating returned pending list must NOT poison the cache!
        r1["pending"].append("9999_poison.sql")
        r2 = pg_runner.get_migration_status()
    assert r2["status"] == "OK" and r2["pending"] == []
    assert call_count["n"] == 1

    # Rotating DATABASE_URL must miss cache.
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/other_db")
    with patch.object(db, "get_connection", side_effect=_ok_conn):
        r3 = pg_runner.get_migration_status()
    assert r3["status"] == "OK" and call_count["n"] == 2

    # Errors must NEVER be cached.
    monkeypatch.setattr(pg_runner, "_STATUS_CACHE", None)

    def _err_conn():
        call_count["n"] += 1
        raise RuntimeError("boom")

    with patch.object(db, "get_connection", side_effect=_err_conn):
        e1 = pg_runner.get_migration_status()
        e2 = pg_runner.get_migration_status()
    assert e1["status"] == "SCHEMA_NOT_READY" and e2["status"] == "SCHEMA_NOT_READY"
    assert call_count["n"] == 4


def test_render_yaml_matches_ci_smoke_env_keys_in_both_modes():
    """Verify render.yaml env keys are set in BOTH startup and release-step runs of docker_render_readyz.yml."""
    import re

    render_txt = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    wf_txt = (REPO_ROOT / ".github/workflows/docker_render_readyz.yml").read_text(encoding="utf-8")
    keys = re.findall(r"^\s*-\s*key:\s*([A-Z0-9_]+)\s*$", render_txt, re.MULTILINE)
    optional_external = {"NEON_AUTH_BASE_URL", "NEON_AUTH_JWKS_URL", "NEON_FUNCTION_HELLO_BASE_URL", "NEON_DATA_API_URL"}
    for k in keys:
        if k in optional_external:
            continue
        occurrences = len(re.findall(rf"-e\s+{re.escape(k)}=", wf_txt))
        assert occurrences >= 2, f"Expected {k} in both startup and release-step docker runs, found {occurrences}"
