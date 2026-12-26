"""Permanent tests for Staging Readiness (Items 1 & 2).

Item 1 — Unauthenticated data leaks:
  - Explicit public-route allow-list: security/public_routes.json
  - Any API route outside the allow-list returning 2xx without auth fails.
  - GET /api/pilot/organizations and /api/v1/pilot/organizations require
    GLOBAL_ADMIN (401 unauth, 403 tenant OWNER).
  - GET /api/telemetry/alerts, POST /api/telemetry/alerts/webhook, and
    /api/v1/neon/* require auth/token.
  - /api/pilot/envelope stays public with aggregate counts only (zero tenant IDs/names).
  - Tenant-A user sees no Tenant-B identifiers in any probed response.

Item 2 — Ordered, idempotent, advisory-locked PG migration runner:
  - Discovers all 51 non-.down.sql migrations in migrations/pg/ sorted deterministically.
  - /readyz reports checks.migrations (status, applied_count, pending list, no secrets).
  - Records missing schema returns 503 SCHEMA_NOT_READY without loosening DDL refusal.
  - On live PG16 (PG16_RUNNER_OWNER_URL, PG16_RUNNER_CONCURRENT_URL, PG16_NON_OWNER_EMPTY_URL):
    fresh empty apply, idempotent second run, concurrent dual runners, /readyz OK,
    Records folder/list + co-worker pairing work, forced RLS + cross-tenant 404 hold,
    non-owner empty DB reports SCHEMA_NOT_READY.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import pathlib
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOW_LIST_PATH = REPO_ROOT / "security" / "public_routes.json"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    base_url: str,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    *,
    token: str = "",
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 20.0,
) -> Tuple[int, Any]:
    hdrs: Dict[str, str] = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base_url + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


def _wait_ready(base_url: str, proc: subprocess.Popen, timeout_s: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Any = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"api_server exited early ({proc.returncode}): {out[-2000:]}")
        try:
            code, _ = _http_json(base_url, "GET", "/healthz", timeout=3.0)
            if code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    raise RuntimeError(f"api_server did not become ready in {timeout_s}s: {last_err}")


def _extract_token(reg_body: Any) -> str:
    if not isinstance(reg_body, dict):
        return ""
    return str(
        reg_body.get("token")
        or reg_body.get("access_token")
        or ((reg_body.get("session") or {}).get("access_token") if isinstance(reg_body.get("session"), dict) else "")
        or ""
    )


def _load_allow_list() -> Set[Tuple[str, str]]:
    data = json.loads(ALLOW_LIST_PATH.read_text(encoding="utf-8"))
    return {(str(r["method"]).upper(), str(r["path"]).rstrip("/") or "/") for r in data["routes"]}


def _discover_api_routes() -> Set[str]:
    src = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
    paths: Set[str] = set()
    for m in re.finditer(r'["\'](/api/[a-zA-Z0-9_./-]+)["\']', src):
        p = m.group(1).rstrip("/")
        if p.endswith("/"):
            continue
        paths.add(p)
    return paths


def _spawn_sqlite_server(tmp_dir: str) -> Tuple[subprocess.Popen, str]:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("DATABASE_URL_UNPOOLED", None)
    env.update({
        "APP_ENV": "staging",
        "ZONATA_DB_DIALECT": "sqlite",
        "ZONATA_ALLOW_DEGRADED": "1",
        "ZONATA_DB_PATH": os.path.join(tmp_dir, "sr_test.db"),
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "MAX_DESIGN_PARTNER_ORGS": "50",
        "ZONATA_PROTECT_METRICS": "1",
        "METRICS_AUTH_TOKEN": secrets.token_hex(24),
        "ZONATA_AUTH_SECRET": secrets.token_hex(32),
        "JWT_SECRET": secrets.token_hex(32),
        "SESSION_SECRET": secrets.token_hex(32),
        "ZONATA_SETTINGS_MASTER_KEY": secrets.token_hex(32),
        "BENCHMARK_VAULT_KEY": secrets.token_hex(32),
        "SECRET_VAULT_KEY": secrets.token_hex(32),
        "KMS_MASTER_KEY": secrets.token_hex(32),
    })
    proc = subprocess.Popen(
        [sys.executable, "api_server.py", str(port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    _wait_ready(base_url, proc)
    return proc, base_url


def test_01_public_allow_list_exists_and_documents_envelope():
    assert ALLOW_LIST_PATH.exists(), "security/public_routes.json must exist"
    data = json.loads(ALLOW_LIST_PATH.read_text(encoding="utf-8"))
    assert data.get("schema_version") == 1
    assert "aggregate_only" in str(data.get("pilot_envelope_decision") or "")
    allow = _load_allow_list()
    assert ("GET", "/api/pilot/organizations") not in allow
    assert ("GET", "/api/v1/pilot/organizations") not in allow
    assert ("GET", "/api/telemetry/alerts") not in allow
    assert ("POST", "/api/telemetry/alerts/webhook") not in allow
    assert ("GET", "/api/v1/neon/services") not in allow
    assert ("POST", "/api/v1/neon/ai/chat") not in allow
    assert ("POST", "/api/v1/neon/functions/invoke") not in allow
    assert ("GET", "/api/pilot/envelope") in allow


def test_02_unauthenticated_api_routes_outside_allow_list_never_return_2xx():
    allow = _load_allow_list()
    discovered = sorted(_discover_api_routes())
    with tempfile.TemporaryDirectory() as tmp:
        proc, base_url = _spawn_sqlite_server(tmp)
        try:
            # First register two tenants so leak endpoints actually have rows to leak!
            pw = "SrTest!" + secrets.token_hex(6)
            c_a, b_a = _http_json(base_url, "POST", "/api/auth/register", {
                "email": f"alpha_{secrets.token_hex(4)}@example.com",
                "name": "Alpha Owner",
                "company_name": "Alpha Leak Guard Corp",
                "password": pw,
            })
            assert c_a in (200, 201), b_a
            c_b, b_b = _http_json(base_url, "POST", "/api/auth/register", {
                "email": f"bravo_{secrets.token_hex(4)}@example.com",
                "name": "Bravo Owner",
                "company_name": "Bravo Secret Holdings",
                "password": pw,
            })
            assert c_b in (200, 201), b_b

            # Explicit high-risk leak probes across GET and POST
            must_block = [
                ("GET", "/api/pilot/organizations"),
                ("GET", "/api/v1/pilot/organizations"),
                ("GET", "/api/telemetry/alerts"),
                ("POST", "/api/telemetry/alerts/webhook"),
                ("GET", "/api/v1/neon/services"),
                ("GET", "/api/v1/neon/auth/config"),
                ("GET", "/api/v1/neon/functions/hello"),
                ("GET", "/api/v1/neon/ai/status"),
                ("GET", "/api/v1/neon/data-api/status"),
                ("POST", "/api/v1/neon/functions/invoke"),
                ("POST", "/api/v1/neon/auth/verify"),
                ("POST", "/api/v1/neon/ai/chat"),
            ]
            leaks: List[str] = []
            for method, path in must_block:
                code, body = _http_json(base_url, method, path, {} if method == "POST" else None)
                if 200 <= code < 300:
                    leaks.append(f"{method} {path} -> HTTP {code}")

            # Probe every literal /api/* route found in api_server.py (GET)
            for path in discovered:
                if ("GET", path) in allow:
                    continue
                code, _ = _http_json(base_url, "GET", path)
                if 200 <= code < 300:
                    leaks.append(f"GET {path} -> HTTP {code} (not in security/public_routes.json)")

            # Also verify /api/pilot/envelope stays public with zero tenant IDs/names
            env_code, env_body = _http_json(base_url, "GET", "/api/pilot/envelope")
            assert env_code == 200, env_body
            env_text = json.dumps(env_body)
            tid_a = (b_a.get("tenant") or {}).get("tenant_id") or (b_a.get("user") or {}).get("tenant_id")
            tid_b = (b_b.get("tenant") or {}).get("tenant_id") or (b_b.get("user") or {}).get("tenant_id")
            for secret_id in (tid_a, tid_b, "Alpha Leak Guard Corp", "Bravo Secret Holdings"):
                assert secret_id and secret_id not in env_text, f"/api/pilot/envelope leaked {secret_id}"

            assert not leaks, f"Unauthenticated routes returning 2xx outside allow-list: {leaks}"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_03_tenant_a_cannot_see_tenant_b_or_platform_admin_routes():
    with tempfile.TemporaryDirectory() as tmp:
        proc, base_url = _spawn_sqlite_server(tmp)
        try:
            pw = "SrIso!" + secrets.token_hex(6)
            email_a = f"tnta_{secrets.token_hex(4)}@example.com"
            email_b = f"tntb_{secrets.token_hex(4)}@example.com"
            c_a, b_a = _http_json(base_url, "POST", "/api/auth/register", {
                "email": email_a,
                "name": "Tenant A Owner",
                "company_name": "Tenant A Unique Industries",
                "password": pw,
            })
            assert c_a in (200, 201), b_a
            tok_a = _extract_token(b_a)
            assert tok_a

            c_b, b_b = _http_json(base_url, "POST", "/api/auth/register", {
                "email": email_b,
                "name": "Tenant B Owner",
                "company_name": "Tenant B Confidential Ventures",
                "password": pw,
            })
            assert c_b in (200, 201), b_b
            tid_b = (b_b.get("tenant") or {}).get("tenant_id") or (b_b.get("user") or {}).get("tenant_id")
            cid_b = (b_b.get("company") or {}).get("company_id") or f"comp_{tid_b}"
            b_markers = [m for m in (tid_b, cid_b, email_b, "Tenant B Confidential Ventures") if m]

            # Platform-admin-only routes must return 403 to a regular tenant OWNER
            for method, path in (
                ("GET", "/api/pilot/organizations"),
                ("GET", "/api/v1/pilot/organizations"),
                ("GET", "/api/telemetry/alerts"),
                ("GET", "/api/v1/neon/services"),
            ):
                code, body = _http_json(base_url, method, path, token=tok_a)
                assert code == 403, f"Tenant OWNER expected 403 on {method} {path}, got {code}: {body}"
                txt = json.dumps(body)
                for marker in b_markers:
                    assert marker not in txt, f"{method} {path} leaked Tenant B marker {marker}"

            # Tenant-scoped endpoints must never expose Tenant B markers
            for path in ("/api/v1/companies", "/api/records/folders", "/api/records/documents", "/api/org/build/status"):
                code, body = _http_json(base_url, "GET", path, token=tok_a)
                assert code < 500, f"{path} returned {code}: {body}"
                txt = json.dumps(body)
                for marker in b_markers:
                    assert marker not in txt, f"{path} leaked Tenant B marker {marker}"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_04_pg_runner_discovers_all_forward_migrations_sorted():
    from migrations.pg_runner import list_pg_migrations

    names = [p.name for p in list_pg_migrations()]
    expected = sorted(
        p.name
        for p in (REPO_ROOT / "migrations" / "pg").glob("*.sql")
        if not p.name.endswith(".down.sql")
    )
    assert names == expected
    assert len(names) >= 51
    assert not any(n.endswith(".down.sql") for n in names)
    assert "0002_approvals_decision_reason.sql" in names
    assert "0002_phase_11_governance_schema.sql" in names
    assert "0003_phase_12_billing_schema.sql" in names
    assert "0003_skill_arena.sql" in names
    assert "0045_step12_p2_records_company.sql" in names
    assert "0049_step12_p6_coworker_computer.sql" in names


def test_05_readyz_reports_migrations_status_without_secrets():
    from core.baseline.health import check_readiness

    code, payload = check_readiness()
    assert code in (200, 503)
    mig = payload["checks"]["migrations"]
    assert "status" in mig
    assert "applied_count" in mig
    assert isinstance(mig.get("pending"), list)
    txt = json.dumps(payload).lower()
    assert "postgresql://" not in txt
    assert "password" not in txt


def test_06_records_missing_schema_returns_503_schema_not_ready(monkeypatch):
    from core import records_workspace as rw

    monkeypatch.setattr(rw.db, "is_postgresql", lambda: True)
    monkeypatch.setattr(rw.db, "pg_tables_ready", lambda conn, *t: False)
    rw._ENSURED_KEYS.clear()

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            class _C:
                def fetchone(self):
                    return None
            return _C()

    monkeypatch.setattr(rw.db, "get_connection", lambda: _FakeConn())
    res = rw.handle_records_workspace_http(
        "GET", "/api/records/folders", {}, None,
        {"user_id": "u1", "role": "OWNER"}, "tnt_x", "comp_x",
    )
    assert res is not None
    status, kind, payload = res
    assert status == 503, f"Expected 503 SCHEMA_NOT_READY, got {status}: {payload}"
    assert kind == "json"
    assert payload.get("code") == "SCHEMA_NOT_READY"


@pytest.mark.skipif(
    not (
        os.environ.get("PG16_RUNNER_OWNER_URL")
        and os.environ.get("PG16_RUNNER_CONCURRENT_URL")
        and os.environ.get("PG16_NON_OWNER_EMPTY_URL")
    ),
    reason="Set PG16_RUNNER_OWNER_URL, PG16_RUNNER_CONCURRENT_URL, and PG16_NON_OWNER_EMPTY_URL for live PG16 runner test",
)
def test_07_pg16_runner_fresh_idempotent_concurrent_rls_and_non_owner():
    import psycopg2
    from migrations.pg_runner import apply_pending_migrations, list_pg_migrations

    owner_url = os.environ["PG16_RUNNER_OWNER_URL"]
    concurrent_url = os.environ["PG16_RUNNER_CONCURRENT_URL"]
    non_owner_url = os.environ["PG16_NON_OWNER_EMPTY_URL"]
    total = len(list_pg_migrations())

    # 1. Fresh empty PG16: runner applies every forward migration cleanly
    res1 = apply_pending_migrations(database_url=owner_url)
    assert res1["status"] == "OK", res1
    assert res1["pending"] == [], res1
    assert res1["applied_count"] == total, res1
    assert len(res1["newly_applied"]) == total, res1

    # 2. Second run is completely idempotent (does nothing)
    res2 = apply_pending_migrations(database_url=owner_url)
    assert res2["status"] == "OK", res2
    assert res2["newly_applied"] == [], res2
    assert res2["applied_count"] == total, res2
    assert res2["pending"] == [], res2

    # 3. Two concurrent runners against another fresh empty PG16 DB serialize via advisory lock
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [
            pool.submit(apply_pending_migrations, database_url=concurrent_url),
            pool.submit(apply_pending_migrations, database_url=concurrent_url),
        ]
        c_results = [f.result() for f in futs]
    for cr in c_results:
        assert cr["status"] == "OK", cr
        assert cr["pending"] == [], cr
        assert cr["applied_count"] == total, cr
    assert sum(len(cr["newly_applied"]) for cr in c_results) == total, c_results

    # 4. Forced RLS holds on Records and Co-worker tables
    with psycopg2.connect(owner_url) as pg:
        with pg.cursor() as cur:
            cur.execute(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname IN ("
                "'record_folders', 'record_documents', 'coworker_nodes', 'coworker_pairing_codes')"
            )
            rows = {r[0]: (bool(r[1]), bool(r[2])) for r in cur.fetchall()}
    for tbl in ("record_folders", "record_documents", "coworker_nodes", "coworker_pairing_codes"):
        assert tbl in rows, f"Missing table {tbl}"
        assert rows[tbl] == (True, True), f"Expected ENABLE+FORCE RLS on {tbl}, got {rows[tbl]}"

    # 5. Boot real api_server against migrated PG16 DB, check /readyz, Records, pairing, cross-tenant 404
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": owner_url,
        "APP_ENV": "staging",
        "ZONATA_DB_DIALECT": "postgresql",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "MAX_DESIGN_PARTNER_ORGS": "50",
        "ZONATA_PROTECT_METRICS": "1",
        "METRICS_AUTH_TOKEN": secrets.token_hex(24),
        "ZONATA_AUTH_SECRET": secrets.token_hex(32),
        "JWT_SECRET": secrets.token_hex(32),
        "SESSION_SECRET": secrets.token_hex(32),
        "ZONATA_SETTINGS_MASTER_KEY": secrets.token_hex(32),
        "BENCHMARK_VAULT_KEY": secrets.token_hex(32),
        "SECRET_VAULT_KEY": secrets.token_hex(32),
        "KMS_MASTER_KEY": secrets.token_hex(32),
    })
    proc = subprocess.Popen(
        [sys.executable, "api_server.py", str(port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_ready(base_url, proc, timeout_s=60)
        rz_code, rz = _http_json(base_url, "GET", "/readyz")
        assert rz_code == 200, f"/readyz failed: {rz_code} {rz}"
        mig = rz["checks"]["migrations"]
        assert mig["status"] == "OK", mig
        assert mig["applied_count"] == total, mig
        assert mig["pending"] == [], mig

        pw = "PgReady!" + secrets.token_hex(6)
        c1, b1 = _http_json(base_url, "POST", "/api/auth/register", {
            "email": f"pgr_a_{secrets.token_hex(4)}@example.com",
            "name": "PGR A",
            "company_name": "PGR Alpha Co",
            "password": pw,
        })
        assert c1 in (200, 201), b1
        tok_a = _extract_token(b1)
        tid_a = (b1.get("tenant") or {}).get("tenant_id") or (b1.get("user") or {}).get("tenant_id") or ""
        cid_a = (b1.get("user") or {}).get("company_id") or (b1.get("company") or {}).get("company_id") or (f"comp_{tid_a}" if tid_a else "")

        c2, b2 = _http_json(base_url, "POST", "/api/auth/register", {
            "email": f"pgr_b_{secrets.token_hex(4)}@example.com",
            "name": "PGR B",
            "company_name": "PGR Bravo Co",
            "password": pw,
        })
        assert c2 in (200, 201), b2
        tok_b = _extract_token(b2)
        tid_b = (b2.get("tenant") or {}).get("tenant_id") or (b2.get("user") or {}).get("tenant_id") or ""
        cid_b = (b2.get("user") or {}).get("company_id") or (b2.get("company") or {}).get("company_id") or (f"comp_{tid_b}" if tid_b else "")

        # Records folder & list work on PG16
        f_code, f_body = _http_json(base_url, "POST", "/api/records/folders", {"name": "Staging Folder"}, token=tok_a)
        assert f_code == 201, f_body
        l_code, l_body = _http_json(base_url, "GET", "/api/records/folders", token=tok_a)
        assert l_code == 200, l_body
        d_code, d_body = _http_json(base_url, "GET", "/api/records/documents", token=tok_a)
        assert d_code == 200, d_body

        # Co-worker pairing code creation works on PG16 (real route: /api/coworker/nodes/pair-code)
        pc_code, pc_body = _http_json(base_url, "POST", "/api/coworker/nodes/pair-code", {}, token=tok_a)
        assert pc_code in (200, 201), pc_body
        pairing_code = str(pc_body.get("pairing_code") or "")
        assert len(pairing_code) >= 8, f"Expected pairing code >= 8 chars, got: {pc_body}"
        assert pc_body.get("code_id"), f"Expected code_id in pair-code response: {pc_body}"
        assert pc_body.get("expires_at"), f"Expected expires_at in pair-code response: {pc_body}"

        # Cross-tenant 404 on Records and Co-worker (both directions)
        assert cid_a and cid_b, f"Expected both company IDs, got cid_a={cid_a!r}, cid_b={cid_b!r}"
        xr_code, _ = _http_json(base_url, "GET", f"/api/records/folders?company_id={cid_b}", token=tok_a)
        assert xr_code == 404, f"Expected 404 cross-tenant records (A->B), got {xr_code}"
        xr_ba_code, _ = _http_json(base_url, "GET", f"/api/records/folders?company_id={cid_a}", token=tok_b)
        assert xr_ba_code == 404, f"Expected 404 cross-tenant records (B->A), got {xr_ba_code}"
        xn_code, _ = _http_json(base_url, "GET", f"/api/coworker/nodes?company_id={cid_b}", token=tok_a)
        assert xn_code == 404, f"Expected 404 cross-tenant coworker nodes (A->B), got {xn_code}"
        xn_ba_code, _ = _http_json(base_url, "GET", f"/api/coworker/nodes?company_id={cid_a}", token=tok_b)
        assert xn_ba_code == 404, f"Expected 404 cross-tenant coworker nodes (B->A), got {xn_ba_code}"
        xpc_code, _ = _http_json(base_url, "POST", "/api/coworker/nodes/pair-code", {"company_id": cid_a}, token=tok_b)
        assert xpc_code == 404, f"Expected 404 cross-tenant pair-code (B->A), got {xpc_code}"

        # Unauthenticated pilot organizations must be 401
        po_unauth, _ = _http_json(base_url, "GET", "/api/pilot/organizations")
        assert po_unauth == 401
        po_owner, _ = _http_json(base_url, "GET", "/api/pilot/organizations", token=tok_a)
        assert po_owner == 403
        assert tok_b
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    # 6. Non-owner role on empty PG16 returns clear SCHEMA_NOT_READY and /readyz returns 503
    no_res = apply_pending_migrations(database_url=non_owner_url)
    assert no_res["status"] == "SCHEMA_NOT_READY", no_res
    assert len(no_res["pending"]) == total, no_res
    assert "postgresql://" not in json.dumps(no_res).lower()

    port2 = _free_port()
    base_url2 = f"http://127.0.0.1:{port2}"
    env2 = env.copy()
    env2["DATABASE_URL"] = non_owner_url
    proc2 = subprocess.Popen(
        [sys.executable, "api_server.py", str(port2)],
        cwd=str(REPO_ROOT),
        env=env2,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_ready(base_url2, proc2, timeout_s=45)
        rz2_code, rz2 = _http_json(base_url2, "GET", "/readyz")
        assert rz2_code == 503, f"Non-owner empty DB /readyz expected 503, got {rz2_code}: {rz2}"
        assert rz2["checks"]["migrations"]["status"] == "SCHEMA_NOT_READY", rz2
        assert len(rz2["checks"]["migrations"]["pending"]) == total, rz2
    finally:
        proc2.terminate()
        try:
            proc2.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc2.kill()


def test_08_integration_migrator_role_has_database_create_privilege():
    """Regression: clean integration init-db-roles must match prod DB CREATE grant for zonata_migrator.

    Without CREATE on the database, migrations 0034 (industries, jurisdictions, benchmarks)
    and 0035 (product, billing, marketplace) fail with InsufficientPrivilege inside
    zonata-migrate even though zonata_migrator owns schema public.
    """
    integ_sh = (REPO_ROOT / "docker" / "init-db-roles.integration.sh").read_text(encoding="utf-8")
    prod_sql = (REPO_ROOT / "docker" / "init-db-roles.sql").read_text(encoding="utf-8")
    assert "GRANT CONNECT, CREATE ON DATABASE" in prod_sql
    assert "GRANT CONNECT, CREATE ON DATABASE" in integ_sh
    assert "REVOKE CREATE ON SCHEMA public FROM zonata_app;" in integ_sh
    assert "REVOKE CREATE ON SCHEMA public FROM zonata_worker;" in integ_sh
    assert "REVOKE CREATE ON SCHEMA public FROM zonata_backup;" in integ_sh
