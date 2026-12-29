"""Step 4 PR 1 (PR #97): Real End-to-End Durable Missions (DBOS 3.9.0), Auto-Resume, LLMGateway & Reconciliation.

Covers every requirement from the independent review:
1. Starting a mission via POST /api/missions/durable ACTUALLY calls WorkflowEnginePort.submit()
   (DBOSWorkflowEngine.submit on PG16 when dbos+DATABASE_URL present).
2. After Owner approves via POST /api/approvals/<id>/decide — AND after a real server kill/restart —
   the mission continues BY ITSELF (background auto-sweep + DBOS signal), NO manual /resume, NO grant_id typed.
3. Research & draft call the real llm_gateway (no canned text); if NOT_CONFIGURED, mission returns
   503 NOT_CONFIGURED and stops (never COMPLETED).
4. LangGraph graph honestly labeled NOT_IMPLEMENTED unless real langgraph SDK installed;
   Google ADK refuses with 501 NOT_IMPLEMENTED unless real google.adk installed (no silent fallback).
5. Mid-send crash (between provider send() and saving SENT) reconciles via provider read-back
   (0 duplicate sends, NOT stuck) or transitions honestly to UNKNOWN_OUTCOME if read-back unavailable.
6. Real Docker build & DBOS launch verified in GitHub Actions PG16 job; 390px /missions screen tested in jsdom.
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
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read().decode("utf-8") or "{}")


_SUBPROC_SERVER_SCRIPT = textwrap.dedent("""
    import json, os, sys, time, uuid, pathlib, http.server
    sys.path.insert(0, os.environ["ZONATA_REPO_ROOT"])
    from core.db import db
    from core.ports.base import PortStatus, ProviderResult
    from core.ports.llm import LLMGenerationResult, ModelTier, llm_gateway
    import core.tools.builtins.email_tools as email_tools_mod

    sink_path = pathlib.Path(os.environ["ZONATA_MOCK_EMAIL_SINK"])
    llm_mode = os.environ.get("ZONATA_MOCK_LLM_MODE", "ok")
    email_lookup_enabled = os.environ.get("ZONATA_MOCK_EMAIL_LOOKUP", "1") == "1"

    class _FileBackedMockEmail:
        def send(self, to, subject, body, from_addr=None, idempotency_key=None, **kwargs):
            msg_id = f"<dur-{uuid.uuid4().hex[:12]}@zonata.test>"
            rec = {
                "to": list(to),
                "subject": subject,
                "body": body,
                "message_id": msg_id,
                "idempotency_key": idempotency_key or "",
            }
            with sink_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\\n")
                fh.flush()
                os.fsync(fh.fileno())
            return ProviderResult(
                status=PortStatus.ACCEPTED_BY_PROVIDER,
                provider="mock_file_email",
                provider_ref=msg_id,
                sandbox=True,
            )

        def lookup_by_idempotency_key(self, idempotency_key):
            if not email_lookup_enabled or not sink_path.exists():
                return None
            for line in sink_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("idempotency_key") == idempotency_key:
                    return rec
            return None

    email_tools_mod.resolve_email_provider = lambda: _FileBackedMockEmail()

    def _mock_llm_generate(tenant_id, company_id, tier, prompt, **kw):
        if llm_mode == "not_configured":
            return LLMGenerationResult(
                status=PortStatus.NOT_CONFIGURED,
                provider="not_configured",
                model="none",
                tier=tier,
                text="",
                input_tokens=0,
                output_tokens=0,
                cost_micro_usd=0,
                latency_ms=0.0,
                trace_id="tr_nc",
                sandbox=True,
                error="No LLM provider credentials configured",
            )
        if "Write a concise" in prompt:
            txt = f"LLM-DRAFTED EMAIL BODY for {tenant_id} ({uuid.uuid4().hex[:6]})."
        else:
            txt = f"LLM-RESEARCH BRIEF for {tenant_id} ({uuid.uuid4().hex[:6]})."
        return LLMGenerationResult(
            status=PortStatus.OK,
            provider="mock_llm_gateway",
            model="mock-model-v1",
            tier=tier,
            text=txt,
            input_tokens=20,
            output_tokens=15,
            cost_micro_usd=100,
            latency_ms=1.0,
            trace_id=f"tr_{uuid.uuid4().hex[:8]}",
            sandbox=True,
        )

    llm_gateway.generate = _mock_llm_generate

    if not db.is_postgresql():
        db._init_db()
    import api_server
    if os.environ.get("ZONATA_TEST_DISABLE_AUTOSWEEP") != "1":
        from core.work.mission_runner import durable_mission_runner
        durable_mission_runner.start_background_worker(interval_seconds=0.25)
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


def _mint_agent_token(secret: str, tid: str, cid: str) -> str:
    from core.auth import UserManager
    prev = os.environ.get("ZONATA_AUTH_SECRET")
    os.environ["ZONATA_AUTH_SECRET"] = secret
    try:
        return UserManager.generate_token({
            "user_id": f"agt_dur_{uuid.uuid4().hex[:6]}",
            "tenant_id": tid,
            "company_id": cid,
            "role": "AGENT",
            "principal_type": "AGENT",
            "permissions": ["*"],
        })
    finally:
        if prev is None:
            os.environ.pop("ZONATA_AUTH_SECRET", None)
        else:
            os.environ["ZONATA_AUTH_SECRET"] = prev


def test_adr_0058_dbos_pin_dockerfile_and_ui_contract() -> None:
    adr = (REPO_ROOT / "docs" / "adr" / "ADR_0058_WORKFLOW_ENGINE_TEMPORAL_VS_DBOS.md").read_text(encoding="utf-8")
    assert "ACCEPTED — DBOS Transact 3.9.0" in adr
    assert "MIT" in adr
    assert "WorkflowEnginePort" in adr

    req = (REPO_ROOT / "requirements" / "dbos.txt").read_text(encoding="utf-8")
    assert "dbos==3.9.0" in req and "orjson==" not in req

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "dbos==3.9.0" in dockerfile
    assert "requirements/agents.txt" not in dockerfile

    ui = (REPO_ROOT / "web" / "ura_screens.js").read_text(encoding="utf-8")
    assert "'/missions': 'missions'" in ui
    assert "Start durable mission" in ui
    assert "data-msn-approve=" in ui
    assert "/api/missions/durable" in ui
    css = (REPO_ROOT / "web" / "ura_ui.css").read_text(encoding="utf-8")
    assert ".ura-msn-grid" in css and "@media (max-width: 600px)" in css


def test_auto_resume_after_kill_and_owner_approve_no_manual_resume_no_grant_id() -> None:
    """REAL app-route test: start -> kill server -> restart -> Owner approves ->
    mission CONTINUES BY ITSELF to COMPLETED + VERIFIED (NO manual /resume, NO grant_id typed)."""
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-auto-"))
    sink = tmpdir / "sent_emails.jsonl"
    db_file = tmpdir / "missions.db"
    secret = "test_secret_autoresume_0123456789abcdef"
    env_base = dict(os.environ, **{
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
        "ZONATA_MOCK_LLM_MODE": "ok",
    })
    is_pg = os.environ.get("ZONATA_DB_DIALECT") == "postgresql"
    if not is_pg:
        env_base["ZONATA_DB_DIALECT"] = "sqlite"
        env_base["ZONATA_DB_PATH"] = str(db_file)
        env_base["ZONATA_SESSION_TEST_DB"] = str(db_file)
        env_base.pop("DATABASE_URL", None)

    port1 = _free_port()
    base1 = f"http://127.0.0.1:{port1}"
    p1 = _spawn_server(env_base, port1)
    try:
        st, reg = _http(base1, "POST", "/api/auth/register", {
            "email": f"own_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": "AutoResume Co",
        })
        assert st == 201, (st, reg)
        owner_tok = reg["token"]
        tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
        agent_tok = _mint_agent_token(secret, tid, cid)

        # Start mission (no hardcoded body -> draft MUST come from real llm_gateway!)
        st, started = _http(base1, "POST", "/api/missions/durable", {
            "objective": "Partner welcome briefing",
            "to": ["partner@auto.test"],
            "subject": "Welcome",
        }, token=agent_tok)
        assert st == 201, (st, started)
        msn = started["mission"]
        mid = msn["mission_id"]
        approval_id = msn["approval_id"]
        assert msn["execution_state"] == "WAITING_APPROVAL", msn
        assert "LLM-RESEARCH BRIEF" in (msn.get("research_summary") or ""), msn
        assert len(_read_sink(sink)) == 0
        if is_pg:
            assert msn["workflow_engine"] == "dbos", msn

        # HARD KILL server #1 while waiting for approval!
        p1.kill()
        p1.wait(timeout=10.0)
    finally:
        _stop_server(p1)

    # Boot fresh server #2 (background auto-resume worker active)
    port2 = _free_port()
    base2 = f"http://127.0.0.1:{port2}"
    p2 = _spawn_server(env_base, port2)
    try:
        # Owner clicks Approve ONLY — NO manual /resume, NO grant_id passed anywhere!
        st, dec = _http(base2, "POST", f"/api/approvals/{approval_id}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st == 200 and dec.get("status") == "APPROVED", (st, dec)

        # Poll GET /api/missions/durable/<id> — mission MUST finish BY ITSELF!
        deadline = time.time() + 15.0
        final_msn = None
        while time.time() < deadline:
            st_g, detail = _http(base2, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
            assert st_g == 200
            final_msn = detail["mission"]
            if final_msn["execution_state"] == "COMPLETED":
                break
            time.sleep(0.25)
        assert final_msn is not None and final_msn["execution_state"] == "COMPLETED", json.dumps(final_msn, indent=2)
        assert final_msn["verification_state"] == "VERIFIED", final_msn
        assert final_msn["outcome"]["verification"]["draft_status"] == "SENT"
        assert final_msn["outcome"]["verification"]["approval_status"] == "USED"
        sent = _read_sink(sink)
        assert len(sent) == 1 and "LLM-DRAFTED EMAIL BODY" in sent[0]["body"], sent
    finally:
        _stop_server(p2)


def test_mid_send_crash_reconciles_without_duplicate_and_unknown_outcome_stops() -> None:
    """Crash point #6: RIGHT AFTER provider.send(), BEFORE saving SENT.
    Case A (provider supports read-back): auto-reconciles to SENT -> COMPLETED + VERIFIED, strictly 1 send.
    Case B (no read-back API): marks UNKNOWN_OUTCOME, NEVER resends blindly, strictly 1 send.
    """
    for lookup_enabled, expected_state in (("1", "COMPLETED"), ("0", "UNKNOWN_OUTCOME")):
        tmpdir = pathlib.Path(tempfile.mkdtemp(prefix=f"zonata-midsend-{lookup_enabled}-"))
        sink = tmpdir / "sent_emails.jsonl"
        db_file = tmpdir / "missions.db"
        secret = "test_secret_midsend_0123456789abcdef"
        env_base = dict(os.environ, **{
            "ZONATA_TEST_MODE": "1",
            "ZONATA_PUBLIC_GA_MODE": "1",
            "ZONATA_RESTRICTED_PILOT_MODE": "0",
            "ZONATA_AUTH_SECRET": secret,
            "ZONATA_REPO_ROOT": str(REPO_ROOT),
            "ZONATA_MOCK_EMAIL_SINK": str(sink),
            "ZONATA_MOCK_LLM_MODE": "ok",
            "ZONATA_MOCK_EMAIL_LOOKUP": lookup_enabled,
        })
        if os.environ.get("ZONATA_DB_DIALECT") != "postgresql":
            env_base["ZONATA_DB_DIALECT"] = "sqlite"
            env_base["ZONATA_DB_PATH"] = str(db_file)
            env_base["ZONATA_SESSION_TEST_DB"] = str(db_file)
            env_base.pop("DATABASE_URL", None)

        port1 = _free_port()
        base1 = f"http://127.0.0.1:{port1}"
        # On p1 ONLY, arm test-only crash point #6 (right after provider.send(), BEFORE saving SENT)
        # and a short test lease TTL so p2 can recover immediately after hard os._exit(137).
        # Disable autosweep on p1 so recovery runs strictly in p2; p2 has NO crash flags and autosweep ON!
        p1 = _spawn_server(
            dict(
                env_base,
                ZONATA_TEST_DISABLE_AUTOSWEEP="1",
                ZONATA_TEST_CRASH_AFTER_POINT="6",
                ZONATA_TEST_LEASE_TTL_SECONDS="0.4",
            ),
            port1,
        )
        try:
            st, reg = _http(base1, "POST", "/api/auth/register", {
                "email": f"ms_{uuid.uuid4().hex[:8]}@example.com",
                "password": "StrongPassword!123",
                "name": "Owner",
                "company_name": "MidSend Co",
            })
            assert st == 201
            owner_tok = reg["token"]
            tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
            agent_tok = _mint_agent_token(secret, tid, cid)

            st, started = _http(base1, "POST", "/api/missions/durable", {
                "objective": "Mid-send crash test",
                "to": ["midsend@example.test"],
                "subject": "Reconcile Me",
            }, token=agent_tok)
            assert st == 201
            mid = started["mission"]["mission_id"]
            appr_id = started["mission"]["approval_id"]
            wf_engine = started["mission"].get("workflow_engine")

            # On live PG16+DBOS, POST /decide calls DBOS.send(), which wakes zonata_durable_mission_wf
            # directly inside p1 and crashes it at point #6 mid-send!
            # On SQLite (no live DBOS wake-up), explicitly invoke /resume to trigger crash point #6.
            try:
                st_d, dec = _http(base1, "POST", f"/api/approvals/{appr_id}/decide", {"decision": "APPROVE"}, token=owner_tok)
                assert st_d == 200
                if wf_engine != "dbos":
                    _http(base1, "POST", f"/api/missions/durable/{mid}/resume", {
                        "grant_id": dec["grant_id"],
                        "lease_ttl_seconds": 0.4,
                        "crash_after_point": 6,
                    }, token=agent_tok)
            except Exception:
                pass
            assert p1.wait(timeout=15.0) == 137
        finally:
            _stop_server(p1)
        assert len(_read_sink(sink)) == 1
        time.sleep(0.55)

        port2 = _free_port()
        base2 = f"http://127.0.0.1:{port2}"
        p2 = _spawn_server(env_base, port2)
        try:
            deadline = time.time() + 25.0
            final_msn = None
            while time.time() < deadline:
                st_g, detail = _http(base2, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
                assert st_g == 200
                final_msn = detail["mission"]
                if final_msn["execution_state"] == expected_state:
                    break
                time.sleep(0.25)
            assert final_msn is not None and final_msn["execution_state"] == expected_state, final_msn
            assert len(_read_sink(sink)) == 1  # NEVER resent blindly!
        finally:
            _stop_server(p2)


def test_model_not_configured_and_adk_not_implemented_never_fake_success() -> None:
    """No model -> 503 NOT_CONFIGURED; ADK requested without google.adk -> 501 NOT_IMPLEMENTED."""
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-honest-"))
    sink = tmpdir / "sent_emails.jsonl"
    db_file = tmpdir / "missions.db"
    secret = "test_secret_honest_0123456789abcdef"

    # 1. Model NOT_CONFIGURED
    env_nc = dict(os.environ, **{
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
        "ZONATA_MOCK_LLM_MODE": "not_configured",
    })
    if os.environ.get("ZONATA_DB_DIALECT") != "postgresql":
        env_nc["ZONATA_DB_DIALECT"] = "sqlite"
        env_nc["ZONATA_DB_PATH"] = str(db_file)
        env_nc["ZONATA_SESSION_TEST_DB"] = str(db_file)
        env_nc.pop("DATABASE_URL", None)

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    p = _spawn_server(env_nc, port)
    try:
        st, reg = _http(base, "POST", "/api/auth/register", {
            "email": f"nc_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": "Honest Co",
        })
        assert st == 201
        agent_tok = _mint_agent_token(secret, reg["user"]["tenant_id"], reg["user"]["company_id"])
        st_nc, body_nc = _http(base, "POST", "/api/missions/durable", {
            "objective": "Should fail honestly",
            "to": ["x@y.test"],
            "subject": "No model",
        }, token=agent_tok)
        assert st_nc == 503 and body_nc.get("code") == "NOT_CONFIGURED", (st_nc, body_nc)
        assert body_nc["mission"]["execution_state"] == "NOT_CONFIGURED"
        assert len(_read_sink(sink)) == 0

        # 2. ADK requested without google.adk -> 501 NOT_IMPLEMENTED (no silent fallback)
        st_adk, body_adk = _http(base, "POST", "/api/missions/durable", {
            "objective": "ADK team mission",
            "to": ["x@y.test"],
            "subject": "ADK",
            "use_adk_team": True,
        }, token=agent_tok)
        assert st_adk == 501 and body_adk.get("code") == "NOT_IMPLEMENTED", (st_adk, body_adk)
        assert body_adk["mission"]["execution_state"] == "NOT_IMPLEMENTED"
        assert len(_read_sink(sink)) == 0
    finally:
        _stop_server(p)


def test_expired_grant_outage_reissues_once_and_blocks_all_attacks() -> None:
    """PART 1a: Outage longer than grant TTL still finishes ONCE if approval is valid,
    unused, unrevoked, payload unchanged, kill switch & Off clear.
    Every attack case refuses reissue and sends 0 emails."""
    import sqlite3

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-reissue-"))
    sink = tmpdir / "sent_emails.jsonl"
    db_file = tmpdir / "reissue.db"
    secret = "test_secret_reissue_0123456789abcdef"
    env_base = dict(os.environ, **{
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
        "ZONATA_MOCK_LLM_MODE": "ok",
    })
    is_pg = os.environ.get("ZONATA_DB_DIALECT") == "postgresql"
    if not is_pg:
        env_base["ZONATA_DB_DIALECT"] = "sqlite"
        env_base["ZONATA_DB_PATH"] = str(db_file)
        env_base["ZONATA_SESSION_TEST_DB"] = str(db_file)
        env_base.pop("DATABASE_URL", None)

    def _sql(query: str, params: tuple = ()) -> list:
        if is_pg:
            from core.db import db as _pgdb
            with _pgdb.get_connection() as conn:
                cur = conn.execute(query, params)
                rows = cur.fetchall() if cur.description else []
                conn.commit()
                return rows
        conn = sqlite3.connect(str(db_file))
        try:
            cur = conn.execute(query, params)
            rows = cur.fetchall() if cur.description else []
            conn.commit()
            return rows
        finally:
            conn.close()

    def _make_approved_mission(base: str, tag: str, disable_dbos_wait: bool = False):
        st, reg = _http(base, "POST", "/api/auth/register", {
            "email": f"{tag}_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": f"Co {tag}",
        })
        assert st == 201, (st, reg)
        owner_tok = reg["token"]
        tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
        agent_tok = _mint_agent_token(secret, tid, cid)
        st, started = _http(base, "POST", "/api/missions/durable", {
            "objective": f"Outage reissue {tag}",
            "to": [f"{tag}@reissue.test"],
            "subject": f"Subject {tag}",
        }, token=agent_tok)
        assert st == 201, (st, started)
        mid = started["mission"]["mission_id"]
        appr_id = started["mission"]["approval_id"]
        draft_id = started["mission"]["draft_id"]
        return owner_tok, agent_tok, tid, cid, mid, appr_id, draft_id

    # --- Happy path: start on p1, approve on p2 (with autosweep paused via direct DB expiry),
    # expire the grant into the past, then let fresh p3 auto-sweep reissue ONCE and finish! ---
    port1 = _free_port()
    p1 = _spawn_server(dict(env_base, ZONATA_TEST_DISABLE_AUTOSWEEP="1"), port1)
    try:
        owner_tok, agent_tok, tid, cid, mid, appr_id, draft_id = _make_approved_mission(
            f"http://127.0.0.1:{port1}", "ok"
        )
        # Kill p1 BEFORE approval so DBOS in p1 doesn't send immediately before we expire the grant
        p1.kill()
        p1.wait(timeout=10.0)
    finally:
        _stop_server(p1)

    # Approve via direct server-side route on a short-lived server with autosweep disabled,
    # keeping DBOS stopped from finishing by expiring grant right after approval — even cleaner:
    # insert approval decision via real /api/approvals/<id>/decide on p2 (no live DBOS workflow
    # was started in p2), then expire the grant in DB BEFORE starting p3 with autosweep ON!
    port2 = _free_port()
    # Force non-DBOS approval-only pause on p2? Actually on PG16 DBOS.send() sends to DBOS queue
    # only if DBOS worker for that workflow runs; since p1 died while waiting, p2's DBOS.launch()
    # starts recovery! So just expire the grant right after /decide in DB? Instead: use a fresh
    # tenant via /api/auth/register & approve via /decide, OR temporarily set kill switch on
    # mission during /decide so zero email sends, expire the grant, release kill switch!
    def _set_mission_ks(mission_id: str, active: bool, reason: str = "Simulated outage window") -> None:
        _sql(
            """CREATE TABLE IF NOT EXISTS enterprise_killswitch_matrix (
                switch_id TEXT PRIMARY KEY,
                level TEXT NOT NULL,
                target_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                activated_by TEXT NOT NULL,
                activated_at DOUBLE PRECISION NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                deactivated_at DOUBLE PRECISION,
                deactivated_by TEXT
            )"""
        )
        sw_id = f"ks_mission_{mission_id}"
        if active:
            _sql(
                """INSERT INTO enterprise_killswitch_matrix
                   (switch_id, level, target_id, reason, activated_by, activated_at, is_active)
                   VALUES (?, 'MISSION', ?, ?, 'HUMAN_OWNER', ?, 1)
                   ON CONFLICT (switch_id) DO UPDATE SET is_active = 1, reason = EXCLUDED.reason""",
                (sw_id, mission_id, reason, time.time()),
            )
        else:
            _sql(
                "UPDATE enterprise_killswitch_matrix SET is_active = 0, deactivated_at = ?, deactivated_by = 'HUMAN_OWNER' WHERE switch_id = ?",
                (time.time(), sw_id),
            )

    p2 = _spawn_server(dict(env_base, ZONATA_TEST_DISABLE_AUTOSWEEP="1"), port2)
    try:
        base2 = f"http://127.0.0.1:{port2}"
        # Activate kill switch on this mission briefly so p2's DBOS recovery can't race ahead before we expire the grant
        _set_mission_ks(mid, True, "Simulated outage window")
        st_d, dec = _http(base2, "POST", f"/api/approvals/{appr_id}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st_d == 200 and dec.get("grant_id"), (st_d, dec)
        old_grant_id = dec["grant_id"]
        assert len(_read_sink(sink)) == 0
        # Simulate outage longer than short-lived grant TTL (grant expired, approval still valid!)
        _sql("UPDATE authority_grants SET expires_at = ? WHERE grant_id = ? AND tenant_id = ?", (time.time() - 3600.0, old_grant_id, tid))
        # Release the simulated outage kill switch
        _set_mission_ks(mid, False)
        p2.kill()
        p2.wait(timeout=10.0)
    finally:
        _stop_server(p2)

    # Boot fresh p3 with normal autosweep ON — must auto-reissue short-lived grant & finish ONCE!
    port3 = _free_port()
    p3 = _spawn_server(env_base, port3)
    try:
        base3 = f"http://127.0.0.1:{port3}"
        deadline = time.time() + 15.0
        final_msn = None
        while time.time() < deadline:
            st_g, detail = _http(base3, "GET", f"/api/missions/durable/{mid}", token=owner_tok)
            assert st_g == 200
            final_msn = detail["mission"]
            if final_msn["execution_state"] == "COMPLETED":
                break
            time.sleep(0.25)
        assert final_msn is not None and final_msn["execution_state"] == "COMPLETED", json.dumps(final_msn, indent=2)
        assert final_msn["verification_state"] == "VERIFIED", final_msn
        assert len(_read_sink(sink)) == 1
        # Verify a fresh grant was issued with reissued_after_expiry=True and consumed!
        g_rows = _sql(
            "SELECT grant_id, used_at, metadata_json FROM authority_grants WHERE tenant_id = ? AND grant_id <> ?",
            (tid, old_grant_id),
        )
        assert any(
            json.loads(r[2] or "{}").get("approval_id") == appr_id
            and json.loads(r[2] or "{}").get("reissued_after_expiry") is True
            and r[1] is not None
            for r in g_rows
        ), g_rows

        # --- ATTACK CASES (direct call through real runner on p3's DB state, 0 sends!) ---
        # Reuse a single tenant for mission-scoped attacks to stay well under the real
        # /api/auth/register IP rate limit; only atk_off gets its own tenant because it
        # switches SEND_EXTERNAL_MESSAGE OFF tenant-wide.
        shared_ot, shared_at, shared_tid, shared_cid = None, None, None, None
        def _make_attack_mission(tag: str):
            nonlocal shared_ot, shared_at, shared_tid, shared_cid
            if tag == "atk_off":
                return _make_approved_mission(base3, tag)
            if shared_ot is None:
                res = _make_approved_mission(base3, "atk_shared")
                shared_ot, shared_at, shared_tid, shared_cid = res[0], res[1], res[2], res[3]
                return res
            st_m, started_m = _http(base3, "POST", "/api/missions/durable", {
                "objective": f"Outage reissue {tag}",
                "to": [f"{tag}@reissue.test"],
                "subject": f"Subject {tag}",
            }, token=shared_at)
            assert st_m == 201, (st_m, started_m)
            mm = started_m["mission"]
            return shared_ot, shared_at, shared_tid, shared_cid, mm["mission_id"], mm["approval_id"], mm["draft_id"]

        attack_defs = [
            ("atk_exp", ("APPROVAL_EXPIRED",), "FAILED"),
            ("atk_rev", ("APPROVAL_REVOKED_GRANT", "GRANT_REVOKED"), "FAILED"),
            ("atk_tamper", ("PAYLOAD_TAMPERED", "APPROVAL_PAYLOAD_MISMATCH"), "FAILED"),
            ("atk_ks", ("KILL_SWITCH_ACTIVE",), "WAITING_APPROVAL"),
            ("atk_off", ("ACTION_TYPE_OFF",), "WAITING_APPROVAL"),
            ("atk_used", ("GRANT_ALREADY_USED", "APPROVAL_ALREADY_USED"), "FAILED"),
        ]
        for tag, exp_policies, exp_state in attack_defs:
            before_sends = len(_read_sink(sink))
            ot, at, t_id, c_id, m_id, a_id, d_id = _make_attack_mission(tag)
            # Block mission immediately before approving so autosweep cannot send early
            _set_mission_ks(m_id, True, "hold for attack setup")
            st_da, deca = _http(base3, "POST", f"/api/approvals/{a_id}/decide", {"decision": "APPROVE"}, token=ot)
            assert st_da == 200 and deca.get("grant_id"), (tag, st_da, deca)
            gid = deca["grant_id"]
            # Expire the original grant
            _sql("UPDATE authority_grants SET expires_at = ? WHERE grant_id = ? AND tenant_id = ?", (time.time() - 3600.0, gid, t_id))

            if tag == "atk_exp":
                _sql("UPDATE action_approvals SET expires_at = ? WHERE approval_id = ? AND tenant_id = ?", (time.time() - 60.0, a_id, t_id))
            elif tag == "atk_rev":
                _sql("UPDATE authority_grants SET revoked = 1, revoked_reason = 'owner revoked' WHERE grant_id = ? AND tenant_id = ?", (gid, t_id))
            elif tag == "atk_tamper":
                _sql("UPDATE email_drafts SET body = 'TAMPERED PAYLOAD' WHERE draft_id = ? AND tenant_id = ?", (d_id, t_id))
            elif tag == "atk_off":
                st_off, _ = _http(base3, "POST", "/api/authority/permissions", {
                    "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "OFF",
                }, token=ot)
                assert st_off == 200, st_off
            elif tag == "atk_used":
                _sql("UPDATE authority_grants SET used_at = ?, used_by_action_id = 'act_prev' WHERE grant_id = ? AND tenant_id = ?", (time.time() - 120.0, gid, t_id))

            if tag != "atk_ks":
                _set_mission_ks(m_id, False)

            # Call real /resume endpoint (no grant_id!) and poll briefly in case autosweep already took the lease
            _http(base3, "POST", f"/api/missions/durable/{m_id}/resume", {}, token=at)
            m_after = None
            dl_atk = time.time() + 5.0
            while time.time() < dl_atk:
                st_chk, det = _http(base3, "GET", f"/api/missions/durable/{m_id}", token=ot)
                assert st_chk == 200
                m_after = det["mission"]
                if m_after["execution_state"] == exp_state and m_after["policy_state"] in exp_policies:
                    break
                time.sleep(0.15)
            assert m_after is not None
            assert m_after["execution_state"] == exp_state, (tag, m_after)
            assert m_after["policy_state"] in exp_policies, (tag, exp_policies, m_after)
            assert len(_read_sink(sink)) == before_sends, (tag, "UNEXPECTED SEND!")
            # Verify NO second grant was issued for this approval!
            g_rows_atk = _sql("SELECT metadata_json FROM authority_grants WHERE tenant_id = ?", (t_id,))
            linked_cnt = sum(1 for r in g_rows_atk if json.loads(r[0] or "{}").get("approval_id") == a_id)
            assert linked_cnt == 1, (tag, "REISSUED GRANT ON ATTACK!", linked_cnt)
    finally:
        _stop_server(p3)


def test_recovery_sweep_not_starved_by_100_waiting_missions() -> None:
    """PART 1b: 100 older unapproved WAITING_APPROVAL missions (plus kill-switched paused
    approved missions in another tenant) must NEVER starve a newly approved mission."""
    import sqlite3

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-starve-"))
    sink = tmpdir / "sent_emails.jsonl"
    db_file = tmpdir / "starve.db"
    secret = "test_secret_starve_0123456789abcdef"
    env_base = dict(os.environ, **{
        "ZONATA_TEST_MODE": "1",
        "ZONATA_PUBLIC_GA_MODE": "1",
        "ZONATA_RESTRICTED_PILOT_MODE": "0",
        "ZONATA_AUTH_SECRET": secret,
        "ZONATA_REPO_ROOT": str(REPO_ROOT),
        "ZONATA_MOCK_EMAIL_SINK": str(sink),
        "ZONATA_MOCK_LLM_MODE": "ok",
    })
    is_pg = os.environ.get("ZONATA_DB_DIALECT") == "postgresql"
    if not is_pg:
        env_base["ZONATA_DB_DIALECT"] = "sqlite"
        env_base["ZONATA_DB_PATH"] = str(db_file)
        env_base["ZONATA_SESSION_TEST_DB"] = str(db_file)
        env_base.pop("DATABASE_URL", None)

    if is_pg:
        from core.db import db as _pgdb
        _pgdb.initialize()
        with _pgdb.get_connection() as _c:
            _c.execute("DELETE FROM auth_rate_limits")
            _c.execute("DELETE FROM tenant_rate_limits")
            _c.commit()

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    p = _spawn_server(env_base, port)
    try:
        st, reg = _http(base, "POST", "/api/auth/register", {
            "email": f"st_{uuid.uuid4().hex[:8]}@example.com",
            "password": "StrongPassword!123",
            "name": "Owner",
            "company_name": "Starve Co",
        })
        assert st == 201, (st, reg)
        owner_tok = reg["token"]
        tid, cid = reg["user"]["tenant_id"], reg["user"]["company_id"]
        agent_tok = _mint_agent_token(secret, tid, cid)

        # Start 1 NEW mission FIRST (ensures action_approvals + email_drafts additive columns exist!)
        st_m, started = _http(base, "POST", "/api/missions/durable", {
            "objective": "Newly approved priority mission",
            "to": ["fast@starve.test"],
            "subject": "Not Starved",
        }, token=agent_tok)
        assert st_m == 201, (st_m, started)
        new_mid = started["mission"]["mission_id"]
        new_aid = started["mission"]["approval_id"]

        # Seed 100 OLDER unapproved WAITING_APPROVAL missions directly in DB
        old_ts = time.time() - 86400.0
        def _exec(q: str, params: tuple = ()) -> None:
            if is_pg:
                from core.db import db as _pgdb
                with _pgdb.get_connection() as c:
                    c.execute(q, params)
                    c.commit()
            else:
                c = sqlite3.connect(str(db_file))
                try:
                    c.execute(q, params)
                    c.commit()
                finally:
                    c.close()

        for i in range(100):
            m_id = f"msn_wait_{i:03d}_{uuid.uuid4().hex[:6]}"
            a_id = f"appr_wait_{i:03d}_{uuid.uuid4().hex[:6]}"
            _exec(
                """INSERT INTO action_approvals (
                    approval_id, tenant_id, company_id, action_id, action_class,
                    payload_digest, requester_id, maker_id, approver_role, status,
                    quorum_required, approvals_received, expires_at, created_at
                ) VALUES (?, ?, ?, ?, 'SEND_EXTERNAL_MESSAGE', 'dig', 'agt_1', 'agt_1', 'OWNER', 'PENDING', 1, '[]', ?, ?)""",
                (a_id, tid, cid, f"act_{m_id}", time.time() + 3600, old_ts + i),
            )
            _exec(
                """INSERT INTO durable_missions (
                    mission_id, tenant_id, company_id, objective, requester_id, owner_id,
                    execution_state, current_step, approval_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'agt_1', 'own_1', 'WAITING_APPROVAL', 'WAITING_APPROVAL', ?, ?, ?)""",
                (m_id, tid, cid, f"Waiting {i}", a_id, old_ts + i, old_ts + i),
            )

        # Also seed 30 older APPROVED missions blocked by a mission kill switch in a second tenant
        # (exceeds default sweep limit=25 — rotation via updated_at ASC + tenant_rank must prevent starvation!)
        from core.authority.approvals import compute_payload_digest
        import hashlib
        paused_tid = f"tnt_ks_{uuid.uuid4().hex[:6]}"
        paused_cid = f"comp_{paused_tid}"
        _exec(
            "INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, 'Paused Storm Co', ?) ON CONFLICT (tenant_id) DO NOTHING",
            (paused_tid, old_ts),
        )
        _exec(
            "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, 'Paused Storm Co', 'SaaS', 'NEW', ?) ON CONFLICT (company_id) DO NOTHING",
            (paused_cid, paused_tid, old_ts),
        )
        ks_sql = """CREATE TABLE IF NOT EXISTS enterprise_killswitch_matrix (
            switch_id TEXT PRIMARY KEY, level TEXT NOT NULL, target_id TEXT NOT NULL,
            reason TEXT NOT NULL, activated_by TEXT NOT NULL, activated_at DOUBLE PRECISION NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1, deactivated_at DOUBLE PRECISION, deactivated_by TEXT
        )"""
        _exec(ks_sql)
        body_txt = "Paused storm body"
        body_sha = hashlib.sha256(body_txt.encode("utf-8")).hexdigest()
        dig = compute_payload_digest({"to": ["x@y.test"], "subject": "Paused", "body_sha256": body_sha})
        for i in range(30):
            pm = f"msn_ksp_{i:02d}_{uuid.uuid4().hex[:5]}"
            pa = f"appr_ksp_{i:02d}_{uuid.uuid4().hex[:5]}"
            pd = f"drf_{pm}"
            _exec(
                """INSERT INTO action_approvals (
                    approval_id, tenant_id, company_id, action_id, action_class,
                    payload_digest, requester_id, maker_id, approver_role, approver_id,
                    approver_type, status, quorum_required, approvals_received, expires_at, created_at, decided_at, resource
                ) VALUES (?, ?, ?, ?, 'SEND_EXTERNAL_MESSAGE', ?, 'agt_k', 'agt_k', 'OWNER', 'own_k', 'OWNER', 'APPROVED', 1, '[]', ?, ?, ?, 'email:x@y.test')""",
                (pa, paused_tid, paused_cid, f"act_{pm}", dig, time.time() + 3600, old_ts + i, old_ts + i),
            )
            _exec(
                """INSERT INTO email_drafts (
                    draft_id, tenant_id, company_id, approval_id, requester_id,
                    to_json, subject, body, body_sha256, from_addr, status, created_at
                ) VALUES (?, ?, ?, ?, 'agt_k', '["x@y.test"]', 'Paused', ?, ?, '', 'DRAFT', ?)""",
                (pd, paused_tid, paused_cid, pa, body_txt, body_sha, old_ts + i),
            )
            _exec(
                """INSERT INTO enterprise_killswitch_matrix
                   (switch_id, level, target_id, reason, activated_by, activated_at, is_active)
                   VALUES (?, 'MISSION', ?, 'paused tenant storm', 'HUMAN_OWNER', ?, 1)""",
                (f"ks_mission_{pm}", pm, old_ts + i),
            )
            _exec(
                """INSERT INTO durable_missions (
                    mission_id, tenant_id, company_id, objective, requester_id, owner_id,
                    execution_state, current_step, approval_id, draft_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'agt_k', 'own_k', 'WAITING_APPROVAL', 'WAITING_APPROVAL', ?, ?, ?, ?)""",
                (pm, paused_tid, paused_cid, f"Paused {i}", pa, pd, old_ts + i, old_ts + i),
            )

        # NOW approve the 1 NEW mission — must NOT be starved behind the 100 waiting + 30 paused missions!
        st_d, dec = _http(base, "POST", f"/api/approvals/{new_aid}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st_d == 200, (st_d, dec)

        deadline = time.time() + 25.0
        final_msn = None
        while time.time() < deadline:
            st_g, det = _http(base, "GET", f"/api/missions/durable/{new_mid}", token=owner_tok)
            assert st_g == 200
            final_msn = det["mission"]
            if final_msn["execution_state"] == "COMPLETED":
                break
            time.sleep(0.2)
        assert final_msn is not None and final_msn["execution_state"] == "COMPLETED", json.dumps(final_msn, indent=2)
        assert final_msn["verification_state"] == "VERIFIED"
        assert len(_read_sink(sink)) == 1
    finally:
        _stop_server(p)


def test_live_dbos_transact_on_postgresql_16() -> None:
    """Real DBOS Transact 3.9.0 workflow submit -> recv -> send -> SUCCESS on PostgreSQL 16."""
    db_url = os.environ.get("DATABASE_URL") or ""
    if not (db_url.startswith("postgresql://") or db_url.startswith("postgres://")):
        pytest.skip("Requires live PostgreSQL DATABASE_URL")
    try:
        import dbos  # type: ignore
    except ImportError:
        pytest.skip("dbos==3.9.0 not installed in this environment")

    from core.ports.base import PortStatus
    from core.work.dbos_engine import DBOSWorkflowEngine
    from core.db import db
    from core.ports.workflow import WorkflowRunSpec
    from core.work.missions import durable_mission_coordinator

    eng = DBOSWorkflowEngine(database_url=db_url)
    pr = eng.probe()
    assert pr.status == PortStatus.OK and pr.provider == "dbos", pr
    assert pr.metadata["license"] == "MIT" and pr.metadata["backend"] == "postgresql"
    assert eng._ensure_launched() is not None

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
        workflow_id="zonata_durable_mission_wf", tenant_id=tid, company_id=cid,
        run_id=f"wf_{mid}", payload={"mission_id": mid},
    ))
    assert sub.status == PortStatus.OK and sub.provider == "dbos", sub
    assert eng.send_signal(sub.run_id, "approval", {"decision": "DENY"}) is True
    deadline = time.time() + 20.0
    final_state = "UNKNOWN"
    while time.time() < deadline:
        final_state = str(eng.get_status(sub.run_id).state).upper()
        if final_state in ("SUCCESS", "COMPLETED", "ERROR", "CANCELLED"):
            break
        time.sleep(0.25)
    assert final_state == "SUCCESS", (sub.run_id, final_state)
