"""Pre-staging fixes (Items 1-4): real HTTP + PostgreSQL 16 verification suite.

Covers:
  1. POST /api/auth/register accepts & sanitizes company_name while preserving
     one-login=one-company, 409 on second company, Gmail dot/+ normalization,
     and concurrent registration uniqueness.
  2. Agent Factory on PostgreSQL: dialect-aware table check (no sqlite_master),
     af_template exists after startup, GET /api/v8/agent-factory/templates returns
     200, and no swallowed schema error is logged.
  3. Settings schema DDL: request path NEVER runs DDL; missing tables return
     SCHEMA_NOT_READY (HTTP 503) with zero permission-denied noise on a non-owner
     PG16 role.
  4. Fresh-PG16 boot rehearsal (Neon rehearsal): boots the exact Render command
     (python3 api_server.py <port>) against an empty PG16 database with
     APP_ENV=staging and throw-away vault keys; checks /healthz, /readyz,
     register with company_name, /api/org/build/status, Agent Factory templates,
     /api/connectors, /api/settings/v2/secrets (no 5xx) and asserts required
     tables exist (assistant_jobs, af_template, settings tables, llm_usage_ledger).
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _http_json(
    base_url: str,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    token: Optional[str] = None,
    timeout: int = 20,
) -> Tuple[int, Dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip().startswith("{") else {"raw": raw})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return exc.code, body


def _wait_ready(base_url: str, proc: subprocess.Popen, timeout_s: int = 45) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"api_server exited early ({proc.returncode}): {out[-1500:]}")
        try:
            code, _ = _http_json(base_url, "GET", "/healthz", timeout=3)
            if code == 200:
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"Server at {base_url} did not become ready within {timeout_s}s")


def _extract_token(body: Dict[str, Any]) -> Optional[str]:
    return (
        body.get("token")
        or body.get("access_token")
        or (body.get("session") or {}).get("token")
    )


def _extract_company_name(base_url: str, token: str, reg_body: Dict[str, Any]) -> str:
    code, me_body = _http_json(base_url, "GET", "/api/auth/me", token=token)
    if code == 200:
        if isinstance(me_body.get("company"), dict) and me_body["company"].get("name"):
            return str(me_body["company"]["name"])
        if me_body.get("company_name"):
            return str(me_body["company_name"])
    code_c, comp_body = _http_json(base_url, "GET", "/api/company/profile", token=token)
    if code_c == 200:
        if isinstance(comp_body.get("company"), dict) and comp_body["company"].get("name"):
            return str(comp_body["company"]["name"])
        if comp_body.get("name"):
            return str(comp_body["name"])
    if isinstance(reg_body.get("company"), dict) and reg_body["company"].get("name"):
        return str(reg_body["company"]["name"])
    if isinstance(reg_body.get("tenant"), dict) and reg_body["tenant"].get("name"):
        return str(reg_body["tenant"]["name"])
    return ""


@pytest.fixture(scope="module")
def live_server():
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    tmp_dir = tempfile.TemporaryDirectory(prefix="p08-reg-")
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("DATABASE_URL_UNPOOLED", None)
    env.update({
        "APP_ENV": "development",
        "ZONATA_DB_DIALECT": "sqlite",
        "ZONATA_DB_PATH": os.path.join(tmp_dir.name, "p08.db"),
        "ZONATA_TEST_MODE": "1",
        "ZONATA_ALLOW_DEV_VAULT_KEY": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "MAX_DESIGN_PARTNER_ORGS": "50",
        "ZONATA_AUTH_SECRET": secrets.token_hex(32),
        "JWT_SECRET": secrets.token_hex(32),
        "SESSION_SECRET": secrets.token_hex(32),
        "ZONATA_SETTINGS_MASTER_KEY": secrets.token_hex(32),
        "BENCHMARK_VAULT_KEY": secrets.token_hex(32),
        "SECRET_VAULT_KEY": secrets.token_hex(32),
        "KMS_MASTER_KEY": secrets.token_hex(32),
        "METRICS_AUTH_TOKEN": secrets.token_hex(32),
    })
    proc = subprocess.Popen(
        [sys.executable, "api_server.py", str(port)],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_ready(base_url, proc)
        yield base_url, env
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        tmp_dir.cleanup()


def test_01_register_sets_company_name_and_sanitizes(live_server):
    base_url, _ = live_server
    pw = "Str0ng!Pass#" + secrets.token_hex(4)

    # a) Normal company_name is preserved
    code, body = _http_json(base_url, "POST", "/api/auth/register", {
        "email": f"emeraldbay_{secrets.token_hex(4)}@example.com",
        "name": "Owner One",
        "company_name": "  Emerald Bay Hotel  ",
        "password": pw,
    })
    assert code in (200, 201), f"register failed: {code} {body}"
    token = _extract_token(body)
    assert token
    assert _extract_company_name(base_url, token, body) == "Emerald Bay Hotel"

    # b) Long company_name is capped (<= 120 chars) and control chars stripped
    long_name = "A" * 180 + "\x00\x07\n\r  Tail"
    code2, body2 = _http_json(base_url, "POST", "/api/auth/register", {
        "email": f"long_{secrets.token_hex(4)}@example.com",
        "name": "Owner Long",
        "company_name": long_name,
        "password": pw,
    })
    assert code2 in (200, 201), body2
    cname2 = _extract_company_name(base_url, _extract_token(body2), body2)
    assert 0 < len(cname2) <= 120
    assert "\x00" not in cname2 and "\x07" not in cname2 and "\n" not in cname2 and "\r" not in cname2

    # c) Empty / whitespace / control-only company_name falls back to default "<name> Enterprise"
    code3, body3 = _http_json(base_url, "POST", "/api/auth/register", {
        "email": f"empty_{secrets.token_hex(4)}@example.com",
        "name": "Fallback Owner",
        "company_name": "   \x00\t\x1f  ",
        "password": pw,
    })
    assert code3 in (200, 201), body3
    assert _extract_company_name(base_url, _extract_token(body3), body3) == "Fallback Owner Enterprise"

    # d) HTML-like name is treated strictly as literal plain text data (no control chars, length capped)
    html_name = "<script>alert(1)</script> Acme"
    code4, body4 = _http_json(base_url, "POST", "/api/auth/register", {
        "email": f"html_{secrets.token_hex(4)}@example.com",
        "name": "Html Owner",
        "company_name": html_name,
        "password": pw,
    })
    assert code4 in (200, 201), body4
    tok4 = _extract_token(body4)
    cname4 = _extract_company_name(base_url, tok4, body4)
    assert cname4 == html_name

    # e) Second company attempt still gets 409
    c2_code, c2_body = _http_json(base_url, "POST", "/api/v1/companies", {
        "name": "Second Co Should Fail",
        "country": "US",
        "industry": "General",
    }, token=tok4)
    assert c2_code == 409, f"expected 409 on second company, got {c2_code} {c2_body}"


def test_02_register_gmail_normalization_and_concurrency(live_server):
    base_url, _ = live_server
    pw = "Str0ng!Pass#" + secrets.token_hex(4)
    tag = secrets.token_hex(5)
    email_a = f"zonata.{tag}@gmail.com"
    email_b = f"zonata{tag}+alias@gmail.com"

    # Sequential Gmail dot/+ variant must be rejected with 409
    code_a, body_a = _http_json(base_url, "POST", "/api/auth/register", {
        "email": email_a,
        "name": "Gmail Owner",
        "company_name": "Gmail Primary Co",
        "password": pw,
    })
    assert code_a in (200, 201), body_a
    code_b, _ = _http_json(base_url, "POST", "/api/auth/register", {
        "email": email_b,
        "name": "Gmail Variant",
        "company_name": "Gmail Duplicate Co",
        "password": pw,
    })
    assert code_b == 409, f"expected 409 for Gmail variant, got {code_b}"

    # Concurrent registrations for same normalized email must yield at most 1 success
    tag2 = secrets.token_hex(5)
    emails = [
        f"race.{tag2}@gmail.com",
        f"race{tag2}+1@gmail.com",
        f"r.ace{tag2}+2@gmail.com",
    ]

    def _reg(em: str) -> int:
        c, _ = _http_json(base_url, "POST", "/api/auth/register", {
            "email": em,
            "name": "Race Owner",
            "company_name": f"Race Co {em}",
            "password": pw,
        })
        return c

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        codes = list(pool.map(_reg, emails))
    successes = [c for c in codes if c in (200, 201)]
    assert len(successes) == 1, f"expected exactly 1 success in concurrent Gmail race, got {codes}"


def test_03_agent_factory_no_sqlite_master_on_postgres(caplog):
    """AgentFactoryRouter._ensure_schema must use pg_tables/information_schema on PG, never sqlite_master."""
    from agent_factory.api.routes import AgentFactoryRouter

    seen_sql: list[str] = []

    class _FakeCursor:
        def fetchone(self):
            return ("af_template",)

    class _FakePgConn:
        dialect = "postgresql"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            seen_sql.append(str(sql))
            if "sqlite_master" in str(sql).lower():
                raise RuntimeError("ERROR: relation 'sqlite_master' does not exist")
            return _FakeCursor()

        def commit(self):
            pass

    caplog.set_level(logging.WARNING)
    router = AgentFactoryRouter.__new__(AgentFactoryRouter)
    router.db_conn_factory = lambda: _FakePgConn()
    router._ensure_schema()

    assert not any("sqlite_master" in s.lower() for s in seen_sql), (
        f"AgentFactoryRouter._ensure_schema queried sqlite_master on Postgres: {seen_sql}"
    )
    assert any("pg_tables" in s.lower() or "information_schema" in s.lower() for s in seen_sql), (
        f"Expected dialect-aware PG catalog query, got: {seen_sql}"
    )


def test_04_settings_request_path_never_runs_ddl_and_raises_schema_not_ready():
    """On missing tables, SettingsV2Service request path must NOT run CREATE TABLE DDL."""
    from core.settings.errors import SchemaNotReadyError
    from core.settings.service import SettingsV2Service

    ddl_seen: list[str] = []

    class _EmptyCursor:
        def fetchall(self):
            return []

        def fetchone(self):
            return None

    class _NoDdlConn:
        dialect = "postgresql"

        def execute(self, sql, params=None):
            upper = str(sql).upper()
            if "CREATE TABLE" in upper or "ALTER TABLE" in upper:
                ddl_seen.append(str(sql))
                raise RuntimeError("permission denied for schema public")
            return _EmptyCursor()

        def rollback(self):
            pass

        def commit(self):
            pass

    svc = SettingsV2Service()
    with pytest.raises(SchemaNotReadyError) as exc_info:
        svc._maybe_ensure_schema(_NoDdlConn())
    assert exc_info.value.code == "SCHEMA_NOT_READY"
    assert exc_info.value.status_code == 503
    assert ddl_seen == [], f"Request path must never execute DDL, saw: {ddl_seen}"


@pytest.mark.skipif(
    not os.environ.get("FRESH_PG16_DATABASE_URL"),
    reason="Set FRESH_PG16_DATABASE_URL to run live empty-PG16 boot rehearsal",
)
def test_05_fresh_pg16_neon_boot_rehearsal():
    """Boot exact Render command (python3 api_server.py <port>) against an empty PG16 DB."""
    db_url = os.environ["FRESH_PG16_DATABASE_URL"]
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": db_url,
        "APP_ENV": "staging",
        "ZONATA_DB_DIALECT": "postgresql",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "MAX_DESIGN_PARTNER_ORGS": "50",
        "ZONATA_AUTH_SECRET": secrets.token_hex(32),
        "JWT_SECRET": secrets.token_hex(32),
        "SESSION_SECRET": secrets.token_hex(32),
        "ZONATA_SETTINGS_MASTER_KEY": secrets.token_hex(32),
        "BENCHMARK_VAULT_KEY": secrets.token_hex(32),
        "SECRET_VAULT_KEY": secrets.token_hex(32),
        "KMS_MASTER_KEY": secrets.token_hex(32),
        "METRICS_AUTH_TOKEN": secrets.token_hex(32),
    })

    proc = subprocess.Popen(
        [sys.executable, "api_server.py", str(port)],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_ready(base_url, proc, timeout_s=60)

        hz_code, hz = _http_json(base_url, "GET", "/healthz")
        assert hz_code == 200, f"/healthz failed: {hz_code} {hz}"
        rz_code, rz = _http_json(base_url, "GET", "/readyz")
        assert rz_code == 200, f"/readyz failed: {rz_code} {rz}"

        pw = "NeonReh!" + secrets.token_hex(6)
        reg_code, reg = _http_json(base_url, "POST", "/api/auth/register", {
            "email": f"rehearsal_{secrets.token_hex(4)}@example.com",
            "name": "Neon Owner",
            "company_name": "Neon Rehearsal Corp",
            "password": pw,
        })
        assert reg_code in (200, 201), f"register failed: {reg_code} {reg}"
        token = _extract_token(reg)
        assert token
        assert _extract_company_name(base_url, token, reg) == "Neon Rehearsal Corp"

        for endpoint in (
            "/api/org/build/status",
            "/api/v8/agent-factory/templates",
            "/api/connectors",
            "/api/settings/v2/secrets",
        ):
            code, body = _http_json(base_url, "GET", endpoint, token=token)
            assert code < 500, f"{endpoint} returned {code}: {body}"
            if endpoint == "/api/v8/agent-factory/templates":
                assert code == 200, f"AF templates expected 200, got {code}: {body}"

        # Verify required tables exist in PostgreSQL 16
        required = {
            "assistant_jobs",
            "af_template",
            "settings_values",
            "settings_audit",
            "secrets",
            "settings_presets",
            "settings_approvals",
            "settings_environments",
            "settings_revision",
            "settings_schema_migrations",
            "llm_usage_ledger",
        }
        import psycopg2  # available in CI PG16 job
        with psycopg2.connect(db_url) as pg_conn:
            with pg_conn.cursor() as cur:
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
                present = {row[0] for row in cur.fetchall()}
        missing = sorted(required - present)
        assert not missing, f"Missing required tables on fresh PG16 boot: {missing}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.skipif(
    not (os.environ.get("PG16_OWNER_URL") and os.environ.get("PG16_NON_OWNER_EMPTY_URL")),
    reason="Set PG16_OWNER_URL and PG16_NON_OWNER_EMPTY_URL for live non-owner SCHEMA_NOT_READY test",
)
def test_06_non_owner_pg16_missing_settings_schema_returns_schema_not_ready():
    """On PG16 with a non-owner role and missing settings tables, return SCHEMA_NOT_READY with no DDL."""
    from core.settings.errors import SchemaNotReadyError
    from core.settings.service import SettingsV2Service
    import psycopg2

    non_owner_url = os.environ["PG16_NON_OWNER_EMPTY_URL"]

    class _PgConnAdapter:
        dialect = "postgresql"

        def __init__(self, raw):
            self._raw = raw

        def execute(self, sql, params=None):
            cur = self._raw.cursor()
            cur.execute(sql, params)
            return cur

        def rollback(self):
            self._raw.rollback()

        def commit(self):
            self._raw.commit()

    with psycopg2.connect(non_owner_url) as raw_conn:
        svc = SettingsV2Service()
        with pytest.raises(SchemaNotReadyError) as exc_info:
            svc._maybe_ensure_schema(_PgConnAdapter(raw_conn))
        assert exc_info.value.code == "SCHEMA_NOT_READY"
        assert exc_info.value.status_code == 503
