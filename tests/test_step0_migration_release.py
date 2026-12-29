"""Tests for Step 0 PR 2: bounded PG migration runner and release-step opt-out."""

from __future__ import annotations

import pathlib
import sys
import types
from typing import Any, List, Tuple

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class _FakeCursor:
    def __init__(self, executed: List[Tuple[str, Any]], *, applied: List[str] | None = None):
        self._executed = executed
        self._applied = list(applied or [])
        self._last_sql = ""

    def execute(self, sql: str, params: Any = None) -> None:
        self._last_sql = sql
        self._executed.append((sql, params))

    def fetchall(self) -> List[Tuple[Any, ...]]:
        if "SELECT migration_name FROM schema_migrations_pg" in self._last_sql:
            return [(name,) for name in self._applied]
        return []

    def fetchone(self) -> Tuple[Any, ...] | None:
        if "to_regclass" in self._last_sql:
            return ("public.schema_migrations_pg",)
        if "to_regprocedure" in self._last_sql:
            return (None,)
        return (1,)

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


class _FakeConn:
    def __init__(self, executed: List[Tuple[str, Any]], *, applied: List[str] | None = None):
        self.autocommit = False
        self._executed = executed
        self._applied = applied
        self.closed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._executed, applied=self._applied)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def _install_fake_psycopg2(
    monkeypatch: pytest.MonkeyPatch,
    connect_calls: List[Tuple[str, dict[str, Any]]],
    executed: List[Tuple[str, Any]],
    *,
    applied: List[str] | None = None,
) -> None:
    fake_mod = types.ModuleType("psycopg2")

    def _connect(dsn: str, **kwargs: Any) -> _FakeConn:
        connect_calls.append((dsn, dict(kwargs)))
        return _FakeConn(executed, applied=applied)

    fake_mod.connect = _connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg2", fake_mod)


def test_apply_pending_migrations_sets_timeouts_and_honors_deadline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    from migrations import pg_runner

    mig_dir = tmp_path / "pg"
    mig_dir.mkdir()
    (mig_dir / "0001_a.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (mig_dir / "0002_b.sql").write_text("SELECT 2;\n", encoding="utf-8")

    connect_calls: List[Tuple[str, dict[str, Any]]] = []
    executed: List[Tuple[str, Any]] = []
    _install_fake_psycopg2(monkeypatch, connect_calls, executed)

    now_val = {"t": 0.0}

    def _fake_monotonic() -> float:
        # Advance time after first migration runs so the deadline stops before 0002_b.sql.
        val = now_val["t"]
        now_val["t"] += 0.4
        return val

    monkeypatch.setattr(pg_runner.time, "monotonic", _fake_monotonic)

    res = pg_runner.apply_pending_migrations(
        database_url="postgresql://user:pass@localhost:5432/testdb",
        migrations_dir=mig_dir,
        connect_timeout_sec=7,
        lock_timeout_ms=4321,
        statement_timeout_ms=9876,
        deadline_sec=1.0,
    )

    assert connect_calls, "expected psycopg2.connect to be called"
    assert connect_calls[0][1].get("connect_timeout") == 7
    sql_texts = [s for s, _ in executed]
    assert any("SET lock_timeout" in s for s in sql_texts)
    assert any("SET statement_timeout" in s for s in sql_texts)
    assert res["status"] == "SCHEMA_NOT_READY"
    assert res["newly_applied"] == ["0001_a.sql"]
    assert res["pending"] == ["0002_b.sql"]
    assert "deadline exceeded" in res.get("error", "")
    assert "pass@" not in res.get("error", "")


def test_get_migration_status_uses_bounded_probe_timeouts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    from migrations import pg_runner

    mig_dir = tmp_path / "pg"
    mig_dir.mkdir()
    (mig_dir / "0001_a.sql").write_text("SELECT 1;\n", encoding="utf-8")

    connect_calls: List[Tuple[str, dict[str, Any]]] = []
    executed: List[Tuple[str, Any]] = []
    _install_fake_psycopg2(monkeypatch, connect_calls, executed, applied=["0001_a.sql"])
    monkeypatch.setenv("PG_MIGRATION_CONNECT_TIMEOUT_SEC", "30")

    res = pg_runner.get_migration_status(
        database_url="postgresql://user:pass@localhost:5432/testdb",
        migrations_dir=mig_dir,
    )

    assert res["status"] == "OK"
    assert connect_calls[0][1].get("connect_timeout") == 5
    assert any("SET statement_timeout = '5000ms'" in s for s, _ in executed)


def test_api_server_and_deploy_configs_support_bounded_release_migrations() -> None:
    api_src = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    assert 'ZONATA_SKIP_STARTUP_MIGRATIONS' in api_src
    assert 'ZONATA_STARTUP_MIGRATION_TIMEOUT_SEC' in api_src
    assert 'apply_pending_migrations(deadline_sec=_mig_deadline)' in api_src

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--start-period=30s" in dockerfile

    render_yaml = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "15 idle minutes" in render_yaml
    assert "ZONATA_SKIP_STARTUP_MIGRATIONS" in render_yaml
    assert "ZONATA_STARTUP_MIGRATION_TIMEOUT_SEC" in render_yaml
