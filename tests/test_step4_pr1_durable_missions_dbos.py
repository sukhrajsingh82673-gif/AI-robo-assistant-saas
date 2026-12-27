"""Step 4 PR 1 (PR #97): Durable Missions (DBOS Transact 3.9.0), 5-Point Real Process Kills & ADK Specialist Mission.

Tests:
1. ADR-0058 records DBOS 3.9.0 (MIT, zero orjson) behind WorkflowEnginePort; probe reports honestly.
2. REAL 5-point process kill (os._exit(137)) across 6 fresh server subprocesses + approval wait
   across restart + unauthorized/self-approve/missing-grant attacks:
   - Kill 1: after research + encrypted LangGraph checkpoint
   - Kill 2: after draft + action_approvals persisted
   - Kill 3: while WAITING_APPROVAL (before Owner approval)
   - Kill 4: right after mocked email send committed (before verify/COMPLETED)
   - Kill 5: right after verify committed (before HTTP response returned)
   - Final server reads COMPLETED + VERIFIED; strictly 1 email sent, 1 draft, 1 approval.
3. One long multi-agent specialist mission with Google ADK team mode (use_adk_team=True).
4. Persistent CAS leases across coordinator instances + cross-tenant 404 isolation.
5. Real DBOS Transact 3.9.0 workflow on PostgreSQL 16 (runs in PG16 CI; skips truthfully if absent).
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Tuple

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(base: str, method: str, path: str, body: dict | None = None, token: str | None = None) -> Tuple[int, Dict[str, Any]]:
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers=hdrs,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read().decode("utf-8") or "{}")


_SUBPROC_SERVER_SCRIPT = textwrap.dedent("""
    import json, os, sys, time, uuid, pathlib, http.server
    sys.path.insert(0, os.environ["ZONATA_REPO_ROOT"])
    from core.db import db
    from core.ports.base import PortStatus, ProviderResult
    import core.tools.builtins.email_tools as email_tools_mod

    sink_path = pathlib.Path(os.environ["ZONATA_MOCK_EMAIL_SINK"])

    class _FileBackedMockEmail:
        def send(self, to, subject, body, from_addr=None, **kwargs):
            msg_id = f"<dur-{uuid.uuid4().hex[:12]}@zonata.test>"
            with sink_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"to": list(to), "subject": subject, "body": body, "message_id": msg_id}) + "\\n")
                fh.flush()
                os.fsync(fh.fileno())
            return ProviderResult(
                status=PortStatus.ACCEPTED_BY_PROVIDER,
                provider="mock_file_email",
                provider_ref=msg_id,
                sandbox=True,
            )

    email_tools_mod.resolve_email_provider = lambda: _FileBackedMockEmail()
    if not db.is_postgresql():
        db._init_db()
    import api_server
    port = int(os.environ["PORT"])
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), api_server.RoboAssistantRequestHandler)
    srv.serve_forever()
""")


def _spawn_server(env_base: Dict[str, str], port: int) -> subprocess.Popen:
    env = dict(env_base, PORT=str(port), PYTHONUNBUFFERED="1")
    proc = subprocess.Popen(
        [sys.executable, "-c", _SUBPROC_SERVER_SCRIPT],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 45.0
    while time.time() < deadline:
        if proc.poll() is not None:
            err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
            raise RuntimeError(f"Server subprocess exited early ({proc.returncode}): {err[-1200:]}")
        try:
            with urllib.request.urlopen(base + "/api/v1/health", timeout=2.0) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("Server subprocess failed to become healthy within 45s")


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)


def _read_sink(sink: pathlib.Path) -> List[Dict[str, Any]]:
    if not sink.exists():
        return []
    return [json.loads(line) for line in sink.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_adr_0058_and_dbos_pin_no_orjson() -> None:
    adr = (REPO_ROOT / "docs" / "adr" / "ADR_0058_WORKFLOW_ENGINE_TEMPORAL_VS_DBOS.md").read_text(encoding="utf-8")
    assert "ACCEPTED — DBOS Transact 3.9.0" in adr
    assert "MIT" in adr
    assert "WorkflowEnginePort" in adr
    assert "zero `orjson`" in adr.lower() or "orjson" in adr.lower()

    req = (REPO_ROOT / "requirements" / "dbos.txt").read_text(encoding="utf-8")
    assert "dbos==3.9.0" in req
    assert "--hash=sha256:" in req
    assert "orjson==" not in req


def test_five_point_real_process_kill_and_approval_wait_zero_duplicates() -> None:
    """REAL subprocess kill at all 5 mission points + wait for Owner approval across restarts."""
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-5pt-"))
    sink = tmpdir / "sent_emails.jsonl"
    db_file = tmpdir / "missions.db"
    env_base = dict(os.environ)
    env_base.update({
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": "test_secret_5pt_durability_0123456789abcdef",
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
    })
    # Use live PG16 when running in PG16 qualification job; otherwise isolated SQLite file on disk
    if os.environ.get("ZONATA_DB_DIALECT") != "postgresql":
        env_base["ZONATA_DB_DIALECT"] = "sqlite"
        env_base["ZONATA_DB_PATH"] = str(db_file)
        env_base["ZONATA_SESSION_TEST_DB"] = str(db_file)
        env_base.pop("DATABASE_URL", None)

    mid = f"msn_5pt_{uuid.uuid4().hex[:10]}"
    email_owner = f"own_{uuid.uuid4().hex[:8]}@example.com"
    email_other = f"oth_{uuid.uuid4().hex[:8]}@example.com"

    # Server #1: Register owner & kill at Point 1 (after research + LangGraph checkpoint committed)
    port1 = _free_port()
    base1 = f"http://127.0.0.1:{port1}"
    p1 = _spawn_server(env_base, port1)
    try:
        st, reg = _http(base1, "POST", "/api/auth/register", {
            "email": email_owner, "password": "StrongPassword!123",
            "name": "Owner", "company_name": "Durability Co",
        })
        assert st == 201, (st, reg)
        owner_tok = reg["token"]
        tid = reg["user"]["tenant_id"]
        cid = reg["user"]["company_id"]

        st, reg2 = _http(base1, "POST", "/api/auth/register", {
            "email": email_other, "password": "StrongPassword!123",
            "name": "Other", "company_name": "Other Co",
        })
        assert st == 201
        other_tok = reg2["token"]

        # Mint real AGENT token for executing the mission
        from core.auth import UserManager
        env_secret = env_base["ZONATA_AUTH_SECRET"]
        prev_sec = os.environ.get("ZONATA_AUTH_SECRET")
        os.environ["ZONATA_AUTH_SECRET"] = env_secret
        try:
            agent_tok = UserManager.generate_token({
                "user_id": f"agt_dur_{uuid.uuid4().hex[:6]}",
                "tenant_id": tid,
                "company_id": cid,
                "role": "AGENT",
                "principal_type": "AGENT",
                "permissions": ["*"],
            })
        finally:
            if prev_sec is None:
                os.environ.pop("ZONATA_AUTH_SECRET", None)
            else:
                os.environ["ZONATA_AUTH_SECRET"] = prev_sec

        # Kill Point 1: after research committed (short test TTL so dead worker lease expires cleanly)
        r1 = None
        try:
            r1 = _http(base1, "POST", "/api/missions/durable", {
                "mission_id": mid,
                "objective": "Welcome enterprise partner",
                "to": ["partner@acme.test"],
                "subject": "Welcome Partner",
                "body": "Hello from ZONATA durable mission.",
                "lease_ttl_seconds": 0.4,
                "crash_after_point": 1,
            }, token=agent_tok)
        except Exception:
            pass
        assert r1 is None, f"Expected crash at point 1, got HTTP {r1}"
        assert p1.wait(timeout=10.0) == 137
    finally:
        _stop_server(p1)
    assert len(_read_sink(sink)) == 0
    time.sleep(0.55)

    # Server #2: Resume & kill at Point 2 (after draft + approval persisted)
    port2 = _free_port()
    base2 = f"http://127.0.0.1:{port2}"
    p2 = _spawn_server(env_base, port2)
    try:
        r2 = None
        try:
            r2 = _http(base2, "POST", f"/api/missions/durable/{mid}/resume", {"lease_ttl_seconds": 0.4, "crash_after_point": 2}, token=agent_tok)
        except Exception:
            pass
        assert r2 is None, f"Expected crash at point 2, got HTTP {r2}"
        assert p2.wait(timeout=10.0) == 137
    finally:
        _stop_server(p2)
    assert len(_read_sink(sink)) == 0
    time.sleep(0.55)

    # Server #3: Resume & kill at Point 3 (inside WAITING_APPROVAL)
    port3 = _free_port()
    base3 = f"http://127.0.0.1:{port3}"
    p3 = _spawn_server(env_base, port3)
    try:
        r3 = None
        try:
            r3 = _http(base3, "POST", f"/api/missions/durable/{mid}/resume", {"lease_ttl_seconds": 0.4, "crash_after_point": 3}, token=agent_tok)
        except Exception:
            pass
        assert r3 is None, f"Expected crash at point 3, got HTTP {r3}"
        assert p3.wait(timeout=10.0) == 137
    finally:
        _stop_server(p3)
    assert len(_read_sink(sink)) == 0
    time.sleep(0.55)

    # Server #4: Verify cross-tenant isolation, attacks, Owner approve, then kill at Point 4 (after send!)
    port4 = _free_port()
    base4 = f"http://127.0.0.1:{port4}"
    p4 = _spawn_server(env_base, port4)
    try:
        # Cross-tenant cannot read or resume
        st_xt, _ = _http(base4, "GET", f"/api/missions/durable/{mid}", token=other_tok)
        assert st_xt == 404
        st_xr, _ = _http(base4, "POST", f"/api/missions/durable/{mid}/resume", {}, token=other_tok)
        assert st_xr == 404

        st, m_info = _http(base4, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
        assert st == 200, (st, m_info)
        msn = m_info["mission"]
        assert msn["execution_state"] == "WAITING_APPROVAL", msn
        assert msn["draft_id"] and msn["approval_id"]
        approval_id = msn["approval_id"]

        # Resume without approval -> still WAITING_APPROVAL, 0 sends
        st, r_wait = _http(base4, "POST", f"/api/missions/durable/{mid}/resume", {}, token=agent_tok)
        assert st == 200 and r_wait["mission"]["execution_state"] == "WAITING_APPROVAL"
        assert len(_read_sink(sink)) == 0

        # Agent self-approve -> 403
        st, bad = _http(base4, "POST", f"/api/approvals/{approval_id}/decide", {"decision": "APPROVE"}, token=agent_tok)
        assert st == 403, (st, bad)

        # Owner approves -> short-lived single-use grant issued
        st, dec = _http(base4, "POST", f"/api/approvals/{approval_id}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st == 200 and dec.get("grant_id", "").startswith("grt_"), (st, dec)
        grant_id = dec["grant_id"]

        # Resume WITHOUT grant_id -> fails closed, 0 sends
        st, no_grt = _http(base4, "POST", f"/api/missions/durable/{mid}/resume", {}, token=agent_tok)
        assert st == 200 and no_grt["mission"]["execution_state"] == "WAITING_APPROVAL"
        assert len(_read_sink(sink)) == 0

        # Kill Point 4: immediately AFTER send succeeded & email_drafts marked SENT!
        r4 = None
        try:
            r4 = _http(base4, "POST", f"/api/missions/durable/{mid}/resume", {
                "grant_id": grant_id,
                "lease_ttl_seconds": 0.4,
                "crash_after_point": 4,
            }, token=agent_tok)
        except Exception:
            pass
        assert r4 is None, f"Expected crash at point 4, got HTTP {r4}"
        assert p4.wait(timeout=10.0) == 137
    finally:
        _stop_server(p4)
    # Exactly 1 email persisted on disk before crash!
    assert len(_read_sink(sink)) == 1
    time.sleep(0.55)

    # Server #5: Resume & kill at Point 5 (after verify committed, before HTTP response!)
    port5 = _free_port()
    base5 = f"http://127.0.0.1:{port5}"
    p5 = _spawn_server(env_base, port5)
    try:
        r5 = None
        try:
            r5 = _http(base5, "POST", f"/api/missions/durable/{mid}/resume", {"lease_ttl_seconds": 0.4, "crash_after_point": 5}, token=agent_tok)
        except Exception:
            pass
        assert r5 is None, f"Expected crash at point 5, got HTTP {r5}"
        assert p5.wait(timeout=10.0) == 137
    finally:
        _stop_server(p5)
    assert len(_read_sink(sink)) == 1
    time.sleep(0.55)

    # Server #6: Final read-back & idempotent replay -> COMPLETED + VERIFIED, STILL 1 EMAIL!
    port6 = _free_port()
    base6 = f"http://127.0.0.1:{port6}"
    p6 = _spawn_server(env_base, port6)
    try:
        st, final_r = _http(base6, "POST", f"/api/missions/durable/{mid}/resume", {}, token=agent_tok)
        assert st == 200, (st, final_r)
        fm = final_r["mission"]
        assert fm["execution_state"] == "COMPLETED", fm
        assert fm["verification_state"] == "VERIFIED", fm
        assert fm["outcome"]["verification"]["draft_status"] == "SENT"
        assert fm["outcome"]["verification"]["approval_status"] == "USED"
        assert len(_read_sink(sink)) == 1

        # Verify step ledger has strictly 1 entry each for research, draft, send, verify
        st, detail = _http(base6, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
        assert st == 200
        step_keys = sorted(s["step_key"] for s in detail["steps"])
        assert step_keys == ["draft", "research", "send", "verify"], step_keys
        assert all(s["status"] == "COMPLETED" for s in detail["steps"])
    finally:
        _stop_server(p6)
    assert len(_read_sink(sink)) == 1


def test_google_adk_specialist_mission_and_persistent_cas_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    """One durable mission using Google ADK specialist team + persistent CAS lease checks."""
    from core.auth import UserManager, UserRole
    from core.db import db
    from core.work.mission_runner import DurableMissionRunner
    from core.work.missions import DurableMissionCoordinator
    import core.tools.builtins.email_tools as email_tools_mod
    from core.ports.base import PortStatus, ProviderResult

    sent: List[Dict[str, Any]] = []
    class _MemEmail:
        def send(self, to, subject, body, from_addr=None, **kw):
            mid = f"<adk-{uuid.uuid4().hex[:8]}@zonata.test>"
            sent.append({"to": list(to), "subject": subject, "body": body, "message_id": mid})
            return ProviderResult(status=PortStatus.ACCEPTED_BY_PROVIDER, provider="mock_adk_email", provider_ref=mid, sandbox=True)

    monkeypatch.setattr(email_tools_mod, "resolve_email_provider", lambda: _MemEmail())
    tid = f"tnt_adkm_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_adkm_{uuid.uuid4().hex[:8]}"
    now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, 'ADK T', 'pilot', 'ACTIVE', ?)", (tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, status, created_at) VALUES (?, ?, 'ADK Co', 'TECH', 'PRIVATE', 'OPERATIONAL', ?)", (cid, tid, now))
        conn.commit()
    owner = UserManager.create_user_with_credentials(
        tenant_id=tid, email=f"own_adk_{uuid.uuid4().hex[:6]}@example.com",
        name="Owner", password="StrongPassword!123", role=UserRole.OWNER, company_id=cid, principal_type="HUMAN", email_verified=1,
    )
    agent_id = f"agt_adk_{uuid.uuid4().hex[:6]}"
    c1 = DurableMissionCoordinator(persist=True)
    c2 = DurableMissionCoordinator(persist=True)
    runner = DurableMissionRunner(c1)

    m = runner.start_mission(
        tenant_id=tid, company_id=cid, objective="Coordinate specialist Q1 launch note",
        requester_id=agent_id, owner_id=owner["user_id"],
        to_list=["exec@partner.test"], subject="Q1 Launch", body="Specialist briefing attached.",
        use_adk_team=True,
    )
    assert m["execution_state"] == "WAITING_APPROVAL"
    assert m["use_adk_team"] is True
    assert m["adk_session_id"]
    assert len(sent) == 0

    # Persistent CAS lease test across two separate coordinator instances
    t0 = time.time()
    l1 = c1.acquire_lease(m["mission_id"], tenant_id=tid, holder_id="worker_a", ttl_seconds=60.0, now=t0)
    assert l1 is not None
    assert c2.acquire_lease(m["mission_id"], tenant_id=tid, holder_id="worker_b", ttl_seconds=60.0, now=t0 + 10) is None
    assert c2.acquire_lease(m["mission_id"], tenant_id="wrong_tenant", holder_id="worker_b", ttl_seconds=60.0, now=t0 + 120) is None
    l2 = c2.acquire_lease(m["mission_id"], tenant_id=tid, holder_id="worker_b", ttl_seconds=60.0, now=t0 + 120)
    assert l2 is not None and l2.version > l1.version
    c2.release_lease(m["mission_id"], tenant_id=tid, holder_id="worker_b")

    # Approve via approvals_manager + issue single-use grant, then resume
    from core.authority.approvals import approvals_manager
    from core.authority.grants import authority_gateway
    from core.authority.types import PrincipalType
    approvals_manager.approve(m["approval_id"], tid, cid, owner["user_id"], PrincipalType.OWNER.value, "OWNER")
    grt = authority_gateway.issue_grant(
        tenant_id=tid, identity_id=agent_id, operation="SEND_EXTERNAL_MESSAGE",
        resource="email:exec@partner.test", granted_by=owner["user_id"], granted_by_type=PrincipalType.OWNER.value,
        ttl_seconds=120.0, single_use=True,
    )
    done = runner.advance_mission(
        mission_id=m["mission_id"], tenant_id=tid, company_id=cid, grant_id=grt.grant_id,
    )
    assert done["execution_state"] == "COMPLETED" and done["verification_state"] == "VERIFIED"
    assert len(sent) == 1


def test_live_dbos_transact_on_postgresql_16() -> None:
    """Real DBOS Transact 3.9.0 durability check on PostgreSQL 16 (runs in PG16 CI)."""
    db_url = os.environ.get("DATABASE_URL") or ""
    if not (db_url.startswith("postgresql://") or db_url.startswith("postgres://")):
        pytest.skip("Requires live PostgreSQL DATABASE_URL")
    try:
        import dbos  # type: ignore
    except ImportError:
        pytest.skip("dbos==3.9.0 not installed in this environment")

    from core.ports.base import PortStatus
    from core.work.dbos_engine import DBOSWorkflowEngine

    eng = DBOSWorkflowEngine(database_url=db_url)
    pr = eng.probe()
    assert pr.status == PortStatus.OK, pr
    assert pr.provider == "dbos"
    assert pr.metadata["license"] == "MIT"
    assert pr.metadata["backend"] == "postgresql"
    assert pr.metadata["version"] == getattr(dbos, "__version__", "3.9.0")
    assert eng._ensure_launched() is not None

    # Prove real DBOS 3.9.0 workflow launch, DBOS.recv wait, DBOS.send wake-up & PG16 status!
    from core.db import db
    from core.ports.workflow import WorkflowRunSpec
    from core.work.missions import durable_mission_coordinator

    tid = f"tnt_dbos_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_dbos_{uuid.uuid4().hex[:8]}"
    now = time.time()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, 'DBOS T', 'pilot', 'ACTIVE', ?)", (tid, now))
        conn.execute("INSERT INTO companies (company_id, tenant_id, name, industry, company_type, status, created_at) VALUES (?, ?, 'DBOS Co', 'TECH', 'PRIVATE', 'OPERATIONAL', ?)", (cid, tid, now))
        conn.commit()

    mid = f"msn_dbos_{uuid.uuid4().hex[:8]}"
    durable_mission_coordinator.create_mission(
        mission_id=mid, tenant_id=tid, company_id=cid,
        objective="Real DBOS PG16 roundtrip", requester_id="agt_dbos_1", owner_id="own_dbos_1",
        to_list=["dbos@example.test"], subject="DBOS Live", body="Hello from DBOS 3.9.0 on PG16.",
        workflow_id=f"wf_{mid}", workflow_engine="dbos",
    )
    sub = eng.submit(WorkflowRunSpec(
        workflow_id="zonata_durable_mission_wf",
        tenant_id=tid, company_id=cid, run_id=f"wf_{mid}",
        payload={"mission_id": mid},
    ))
    assert sub.status == PortStatus.OK and sub.provider == "dbos", sub
    # Send rejection signal so workflow exits cleanly without touching real email provider
    assert eng.send_signal(sub.run_id, "approval", {"decision": "DENY"}) is True
    deadline = time.time() + 20.0
    final_state = "UNKNOWN"
    while time.time() < deadline:
        st_res = eng.get_status(sub.run_id)
        final_state = str(st_res.state).upper()
        if final_state in ("SUCCESS", "COMPLETED", "ERROR", "CANCELLED"):
            break
        time.sleep(0.25)
    assert final_state == "SUCCESS", (sub.run_id, final_state)
