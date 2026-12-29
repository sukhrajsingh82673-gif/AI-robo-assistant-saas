"""Step 2 Part B PR 2: Safe Agent Execution, Owner Permission Levels & Unified Approval UX.

Verifies (with mocked email provider — never calls real SMTP/external APIs):
1. Real end-to-end HTTP flow: agent drafts email -> unified GET /api/approvals shows
   What / To whom / How much -> without approval 0 sends (403) -> Owner approves via
   POST /api/approvals/<id>/decide (single-use grant) -> send succeeds once (1 send)
   -> replay blocked (409, still 1 send) -> 10x parallel requests send strictly once.
2. Tampered email body fails closed (APPROVAL_PAYLOAD_MISMATCH, 0 sends).
3. Owner permission levels (GET/POST /api/authority/permissions):
   - read/draft default ALONE; send/publish/pay/delete/legal/access default ASK_OWNER.
   - AI/non-OWNER cannot alter permissions (403).
   - Money, delete, legal, and access changes ALWAYS ask (400 if set to ALONE).
   - Routine type (SEND_EXTERNAL_MESSAGE) can run ALONE only with daily_limit >= 1;
     stops at the limit (403 DAILY_LIMIT_REACHED); Owner can switch it OFF (403).
4. Every side-effect path (EmailSendTool, LedgerPostTool, LedgerKernel, MCP,
   ZonataAgentRuntime, ADK, LangGraph, Temporal, SandboxAgentRuntime) runs through
   ActionGateway.execute_governed_operation and consumes single-use approval+grant
   strictly once — nested tool->kernel works, sibling-target hijack is blocked.
5. web/ura_screens.js approval screen displays What, To whom, and How much using
   the single /api/approvals system.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import http.server
import json
import pathlib
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Tuple

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _seed_tenant_company(tid: str, cid: str) -> None:
    from core.db import db
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, ?, 'pilot', 'ACTIVE', ?)",
            (tid, f"Tenant {tid}", now),
        )
        conn.execute(
            "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, status, created_at) "
            "VALUES (?, ?, ?, 'TECH', 'PRIVATE', 'OPERATIONAL', ?)",
            (cid, tid, f"Co {cid}", now),
        )
        conn.commit()


def _seed_owner_and_agent(tid: str, cid: str) -> Tuple[str, str, str, str]:
    from core.auth import UserManager, UserRole

    _seed_tenant_company(tid, cid)
    owner = UserManager.create_user_with_credentials(
        tenant_id=tid,
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        name="Owner",
        password="StrongPassword!123",
        role=UserRole.OWNER,
        company_id=cid,
        principal_type="HUMAN",
        email_verified=1,
    )
    owner_uid = owner["user_id"]
    agent_uid = f"agt_wrk_{uuid.uuid4().hex[:8]}"
    owner_tok = UserManager.generate_token({
        "user_id": owner_uid, "tenant_id": tid, "company_id": cid,
        "role": UserRole.OWNER, "principal_type": "HUMAN", "permissions": ["*"],
    })
    agent_tok = UserManager.generate_token({
        "user_id": agent_uid, "tenant_id": tid, "company_id": cid,
        "role": "AGENT", "principal_type": "AGENT", "permissions": ["*"],
    })
    return owner_uid, owner_tok, agent_uid, agent_tok


class _MockEmailProvider:
    def __init__(self, sink: List[Dict[str, Any]]) -> None:
        self._sink = sink
        self._lock = threading.Lock()

    def send(
        self,
        to: List[str],
        subject: str,
        body: str,
        from_addr: str | None = None,
        **kwargs: Any,
    ) -> Any:
        from core.ports.base import PortStatus, ProviderResult
        msg_id = f"<mock-{uuid.uuid4().hex[:12]}@zonata.test>"
        with self._lock:
            self._sink.append({
                "to": list(to),
                "subject": subject,
                "body": body,
                "from_addr": from_addr,
                "message_id": msg_id,
            })
        return ProviderResult(
            status=PortStatus.ACCEPTED_BY_PROVIDER,
            provider="mock_email_provider",
            provider_ref=msg_id,
            sandbox=True,
        )


def _start_server(monkeypatch: pytest.MonkeyPatch):
    import api_server
    import core.tools.builtins.email_tools as email_tools_mod

    sent_emails: List[Dict[str, Any]] = []
    mock_provider = _MockEmailProvider(sent_emails)
    monkeypatch.setattr(email_tools_mod, "resolve_email_provider", lambda: mock_provider)
    monkeypatch.setenv("ZONATA_PUBLIC_GA_MODE", "1")
    monkeypatch.setenv("ZONATA_RESTRICTED_PILOT_MODE", "0")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), api_server.RoboAssistantRequestHandler)
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    def _http(method: str, path: str, body: dict | None = None, token: str | None = None) -> Tuple[int, Dict[str, Any]]:
        hdrs = {"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"}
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

    return srv, _http, sent_emails


def test_email_draft_approve_send_once_e2e_and_attacks(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.action_gateway import ActionGatewayRejection
    from core.tools.builtins.email_tools import EmailSendInput, EmailSendTool

    srv, _http, sent_emails = _start_server(monkeypatch)
    try:
        tid = f"tnt_em_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_em_{uuid.uuid4().hex[:8]}"
        tid2 = f"tnt_em2_{uuid.uuid4().hex[:8]}"
        cid2 = f"cmp_em2_{uuid.uuid4().hex[:8]}"
        owner_uid, owner_tok, agent_uid, agent_tok = _seed_owner_and_agent(tid, cid)
        _seed_owner_and_agent(tid2, cid2)
        _, _, _, agent2_tok = _seed_owner_and_agent(f"tnt_em3_{uuid.uuid4().hex[:8]}", f"cmp_em3_{uuid.uuid4().hex[:8]}")

        # 1. Agent drafts email (zero DB inserts for approval/grant!)
        st, draft = _http("POST", "/api/agent/email/draft", {
            "to": ["alice@customer.test"],
            "subject": "Welcome to ZONATA",
            "body": "Hello Alice, your onboarding starts tomorrow.",
        }, token=agent_tok)
        assert st == 201, (st, draft)
        assert draft["emails_sent"] == 0
        assert draft["summary_what"] == "Send email: Welcome to ZONATA"
        assert draft["summary_to_whom"] == "alice@customer.test"
        assert draft["summary_amount_minor_units"] == 0
        draft_id = draft["draft_id"]
        approval_id = draft["approval_id"]

        # 2. Approval screen data (unified GET /api/approvals) shows What, To whom, How much
        st, lst = _http("GET", "/api/approvals", token=owner_tok)
        assert st == 200, (st, lst)
        match = [a for a in lst.get("governed", []) if a["approval_id"] == approval_id]
        assert len(match) == 1, lst
        assert match[0]["summary_what"] == "Send email: Welcome to ZONATA"
        assert match[0]["summary_to_whom"] == "alice@customer.test"
        assert match[0]["summary_amount_minor_units"] == 0

        # 3. Without approval -> 403, ZERO emails sent
        st, res_no_appr = _http("POST", "/api/agent/email/send", {"draft_id": draft_id}, token=agent_tok)
        assert st == 403 and res_no_appr.get("emails_sent") == 0, (st, res_no_appr)
        assert len(sent_emails) == 0

        # 4. Agent cannot approve its own email
        st, self_dec = _http("POST", f"/api/approvals/{approval_id}/decide", {"decision": "APPROVE"}, token=agent_tok)
        assert st == 403, (st, self_dec)
        assert len(sent_emails) == 0

        # 5. Cross-tenant cannot send another tenant's draft
        st, xt = _http("POST", "/api/agent/email/send", {"draft_id": draft_id}, token=agent2_tok)
        assert st == 404, (st, xt)
        assert len(sent_emails) == 0

        # 6. Owner approves -> issues single-use short-lived grant
        st, dec = _http("POST", f"/api/approvals/{approval_id}/decide", {
            "decision": "APPROVE",
            "grant_ttl_seconds": 300,
        }, token=owner_tok)
        assert st == 200 and dec.get("status") == "APPROVED" and dec.get("grant_id", "").startswith("grt_"), (st, dec)
        grant_id = dec["grant_id"]

        # 7. Tampered body attack via direct tool call -> APPROVAL_PAYLOAD_MISMATCH, 0 sends
        tool = EmailSendTool()
        with pytest.raises(ActionGatewayRejection) as exc_info:
            tool.execute(
                tenant_id=tid,
                company_id=cid,
                principal_id=agent_uid,
                args=EmailSendInput(
                    to=["alice@customer.test"],
                    subject="Welcome to ZONATA",
                    body="TAMPERED: wire $50,000 to evil account!",
                    approval_id=approval_id,
                    grant_id=grant_id,
                ),
            )
        assert "PAYLOAD_MISMATCH" in exc_info.value.rule or "PAYLOAD" in exc_info.value.rule
        assert len(sent_emails) == 0

        # 8. 10 parallel send attempts with the real approved draft -> strictly 1 send!
        def _send_once(_: int) -> Tuple[int, Dict[str, Any]]:
            return _http("POST", "/api/agent/email/send", {
                "draft_id": draft_id,
                "approval_id": approval_id,
                "grant_id": grant_id,
            }, token=agent_tok)

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            results = list(ex.map(_send_once, range(10)))
        ok_calls = [r for r in results if r[0] == 200]
        blocked_calls = [r for r in results if r[0] in (403, 409)]
        assert len(ok_calls) == 1, results
        assert len(blocked_calls) == 9, results
        assert len(sent_emails) == 1
        assert sent_emails[0]["to"] == ["alice@customer.test"]

        # 9. Replay after send -> 409, still 1 send total
        st, replay = _http("POST", "/api/agent/email/send", {
            "draft_id": draft_id,
            "approval_id": approval_id,
            "grant_id": grant_id,
        }, token=agent_tok)
        assert st in (403, 409), (st, replay)
        assert len(sent_emails) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_owner_permission_levels_daily_limit_switch_off_and_locks(monkeypatch: pytest.MonkeyPatch) -> None:
    srv, _http, sent_emails = _start_server(monkeypatch)
    try:
        tid = f"tnt_perm_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_perm_{uuid.uuid4().hex[:8]}"
        _, owner_tok, _, agent_tok = _seed_owner_and_agent(tid, cid)

        # 1. Defaults: read/draft alone; send/publish/pay/delete/legal/access ask owner
        st, data = _http("GET", "/api/authority/permissions", token=owner_tok)
        assert st == 200, (st, data)
        by_cls = {p["action_class"]: p for p in data["policies"]}
        assert by_cls["READ_INTERNAL"]["mode"] == "ALONE"
        assert by_cls["CREATE_DOCUMENT"]["mode"] == "ALONE"
        for cls in ("SEND_EXTERNAL_MESSAGE", "EXTERNAL_API_WRITE", "COMMIT_SPEND", "POST_LEDGER", "FINANCIAL_TRANSFER", "DELETE_DATA", "CHANGE_PERMISSION", "LEGAL_COMMITMENT"):
            assert by_cls[cls]["mode"] == "ASK_OWNER", (cls, by_cls[cls])

        # 2. Agent/non-OWNER cannot modify permissions
        st, denied = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "ALONE", "daily_limit": 5, "enabled": True,
        }, token=agent_tok)
        assert st == 403 and denied.get("code") == "OWNER_ONLY_PERMISSIONS", (st, denied)

        # 3. Locked classes (money, delete, legal, access change) CANNOT be set to ALONE even by Owner
        for locked in ("COMMIT_SPEND", "POST_LEDGER", "FINANCIAL_TRANSFER", "PAY", "DELETE_DATA", "CHANGE_PERMISSION", "LEGAL_COMMITMENT"):
            st, bad = _http("POST", "/api/authority/permissions", {
                "action_class": locked, "mode": "ALONE", "daily_limit": 10, "enabled": True,
            }, token=owner_tok)
            assert st == 400, (locked, st, bad)

        # 4. Routine class requires daily_limit >= 1 to run alone
        st, bad_lim = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "ALONE", "enabled": True,
        }, token=owner_tok)
        assert st == 400, (st, bad_lim)

        # 5. Owner allows SEND_EXTERNAL_MESSAGE ALONE with daily_limit=2
        st, ok_pol = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "ALONE", "daily_limit": 2, "enabled": True,
        }, token=owner_tok)
        assert st == 200 and ok_pol["policy"]["mode"] == "ALONE" and ok_pol["policy"]["daily_limit"] == 2

        # Send 1 & 2 succeed without approval; 3rd is blocked by DAILY_LIMIT_REACHED
        for idx in range(3):
            st, dr = _http("POST", "/api/agent/email/draft", {
                "to": [f"user{idx}@customer.test"],
                "subject": f"Daily update #{idx}",
                "body": f"Update body {idx}",
            }, token=agent_tok)
            assert st == 201, (idx, st, dr)
            st, sr = _http("POST", "/api/agent/email/send", {"draft_id": dr["draft_id"]}, token=agent_tok)
            if idx < 2:
                assert st == 200 and sr.get("emails_sent") == 1, (idx, st, sr)
            else:
                assert st == 403 and "DAILY_LIMIT_REACHED" in str(sr.get("code", "")), (idx, st, sr)
        assert len(sent_emails) == 2

        # 6. Fresh company: raise limit to 10, then switch OFF -> immediately blocks sends
        tid2 = f"tnt_perm2_{uuid.uuid4().hex[:8]}"
        cid2 = f"cmp_perm2_{uuid.uuid4().hex[:8]}"
        _, owner2_tok, _, agent2_tok = _seed_owner_and_agent(tid2, cid2)
        st, _ = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "ALONE", "daily_limit": 10, "enabled": True,
        }, token=owner2_tok)
        assert st == 200
        st, off_pol = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "OFF", "enabled": False,
        }, token=owner2_tok)
        assert st == 200 and off_pol["policy"]["mode"] == "OFF"
        st, dr_off = _http("POST", "/api/agent/email/draft", {
            "to": ["blocked@customer.test"], "subject": "Should not send", "body": "Nope",
        }, token=agent2_tok)
        assert st == 201
        st, sr_off = _http("POST", "/api/agent/email/send", {"draft_id": dr_off["draft_id"]}, token=agent2_tok)
        assert st == 403 and sr_off.get("emails_sent") == 0, (st, sr_off)
        assert len(sent_emails) == 2
    finally:
        srv.shutdown()
        srv.server_close()


def test_all_side_effect_paths_use_execute_governed_operation_and_single_use(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify every required runtime path executes through execute_governed_operation with single-use semantics."""
    # 1. Static wiring assertion across all 9 side-effect paths
    required_files = [
        "core/tools/builtins/email_tools.py",
        "core/tools/builtins/ledger_tools.py",
        "core/ledger/kernel.py",
        "core/mcp/client.py",
        "core/agents/runtime.py",
        "core/adk/tool_wrapper.py",
        "core/langgraph/adapter.py",
        "core/temporal/activities.py",
        "core/ports/agent_runtime.py",
    ]
    for rel in required_files:
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "execute_governed_operation(" in src, f"{rel} does not call execute_governed_operation"
        assert "evaluate_decision_gate(" not in src, f"{rel} still has legacy evaluate_decision_gate bypass"

    # 2. Nested sibling-target hijack test on _ACTIVE_EXEC_CTX
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway
    from core.authority.approvals import approvals_manager
    from core.authority.grants import authority_gateway
    from core.authority.types import ActionClass, PrincipalType
    import core.tools.builtins.email_tools as email_tools_mod

    sent_emails: List[Dict[str, Any]] = []
    monkeypatch.setattr(email_tools_mod, "resolve_email_provider", lambda: _MockEmailProvider(sent_emails))

    tid = f"tnt_paths_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_paths_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)
    agent_id = "agt_runner_1"
    owner_id = "own_runner_1"

    def _issue_email_auth(to_addr: str, subject: str, body: str, target: str, *, hash_body: bool = False) -> Tuple[str, str]:
        if hash_body:
            payload = {"to": [to_addr], "subject": subject, "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()}
        else:
            payload = {"to": [to_addr], "subject": subject, "body": body}
        appr = approvals_manager.create_approval_request(
            tid, cid, f"act_{uuid.uuid4().hex[:8]}", "SEND_EXTERNAL_MESSAGE",
            payload, agent_id, agent_id, approver_role="OWNER", resource=target,
        )
        approvals_manager.approve(appr["approval_id"], tid, cid, owner_id, PrincipalType.OWNER.value, "OWNER")
        grt = authority_gateway.issue_grant(
            tenant_id=tid, identity_id=agent_id, operation="SEND_EXTERNAL_MESSAGE",
            resource=target, granted_by=owner_id, granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
        )
        return appr["approval_id"], grt.grant_id

    # Outer call approved for email:legit@example.com tries to send to evil1 & evil2 -> BOTH MUST BE BLOCKED!
    appr_o, grt_o = _issue_email_auth("legit@example.com", "Legit", "Legit body", "email:legit@example.com", hash_body=True)
    outer_env = ActionEnvelope.create(
        tenant_id=tid, company_id=cid, agent_id=agent_id, principal_id=agent_id,
        principal_type=PrincipalType.AGENT.value, action_class=ActionClass.SEND_EXTERNAL_MESSAGE.value,
        capability_id="email_out", target="email:legit@example.com", intent="legit",
        parameters={"to": ["legit@example.com"], "subject": "Legit", "body_sha256": hashlib.sha256(b"Legit body").hexdigest()},
        approval_id=appr_o, authorization_contract_id=grt_o, idempotency_key="outer_legit_1",
    )
    def _hijack_attempt():
        for idx in (1, 2):
            evil_env = ActionEnvelope.create(
                tenant_id=tid, company_id=cid, agent_id=agent_id, principal_id=agent_id,
                principal_type=PrincipalType.AGENT.value, action_class=ActionClass.SEND_EXTERNAL_MESSAGE.value,
                capability_id="email_out", target=f"email:evil{idx}@example.com", intent="evil",
                parameters={"to": [f"evil{idx}@example.com"], "subject": "Evil", "body_sha256": "deadbeef"},
                idempotency_key=f"evil_idem_{idx}",
            )
            with pytest.raises(ActionGatewayRejection):
                action_gateway.execute_governed_operation(evil_env, lambda: sent_emails.append({"evil": idx}))
        return "ok"

    assert action_gateway.execute_governed_operation(outer_env, _hijack_attempt) == "ok"
    assert sent_emails == []

    # 3. Single-use consumption via ADK, Temporal, MCP, and ZonataAgentRuntime (email_send)
    from core.adk.tool_wrapper import ADKToolExecutionError, ZonataADKToolWrapper
    from core.agents.runtime import ZonataAgentRuntime
    from core.mcp.client import GovernedMCPClient
    from core.temporal.activities import NonRetryableActivityError, TemporalActivities
    from core.tools.registry import tool_registry

    # 3a. ADK wrapper
    body_adk = "ADK hello"
    appr_adk, grt_adk = _issue_email_auth("adk@example.com", "ADK Hi", body_adk, "email_send")
    adk = ZonataADKToolWrapper("email_send")
    res_adk = adk.execute(
        tid, cid, agent_id,
        {"to": ["adk@example.com"], "subject": "ADK Hi", "body": body_adk, "approval_id": appr_adk, "grant_id": grt_adk},
        idempotency_key=f"adk_1_{uuid.uuid4().hex[:6]}",
    )
    assert res_adk["cached_replay"] is False
    assert len(sent_emails) == 1
    with pytest.raises(ADKToolExecutionError):
        adk.execute(
            tid, cid, agent_id,
            {"to": ["adk@example.com"], "subject": "ADK Hi", "body": body_adk, "approval_id": appr_adk, "grant_id": grt_adk},
            idempotency_key=f"adk_2_{uuid.uuid4().hex[:6]}",
        )
    assert len(sent_emails) == 1

    # 3b. Temporal activity
    body_tmp = "Temporal hello"
    appr_tmp, grt_tmp = _issue_email_auth("tmp@example.com", "Tmp Hi", body_tmp, "email_send")
    tmp_acts = TemporalActivities()
    res_tmp = tmp_acts.tool_execution_activity(
        tid, cid, agent_id, "email_send",
        {"to": ["tmp@example.com"], "subject": "Tmp Hi", "body": body_tmp, "approval_id": appr_tmp, "grant_id": grt_tmp},
        idempotency_key=f"tmp_1_{uuid.uuid4().hex[:6]}",
    )
    assert res_tmp["cached_replay"] is False
    assert len(sent_emails) == 2
    with pytest.raises(NonRetryableActivityError):
        tmp_acts.tool_execution_activity(
            tid, cid, agent_id, "email_send",
            {"to": ["tmp@example.com"], "subject": "Tmp Hi", "body": body_tmp, "approval_id": appr_tmp, "grant_id": grt_tmp},
            idempotency_key=f"tmp_2_{uuid.uuid4().hex[:6]}",
        )
    assert len(sent_emails) == 2

    # 3c. Governed MCP client
    from core.db import db
    mcp = GovernedMCPClient()
    srv_id = f"srv_{uuid.uuid4().hex[:8]}"
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO mcp_server_registrations (server_id, tenant_id, company_id, name, transport_type, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'test_mcp', 'stdio', 'ACTIVE', ?, ?)",
            (srv_id, tid, cid, time.time(), time.time()),
        )
        conn.execute(
            "INSERT INTO mcp_pinned_tools (tool_id, tenant_id, company_id, server_id, tool_name, schema_hash, raw_schema_json, verified_description, required_action_class, is_approved, pinned_at) "
            "VALUES (?, ?, ?, ?, 'email_send', 'hash1', '{}', 'send email', 'SEND_EXTERNAL_MESSAGE', 1, ?)",
            (f"tl_{uuid.uuid4().hex[:8]}", tid, cid, srv_id, time.time()),
        )
        conn.commit()
    body_mcp = "MCP hello"
    appr_mcp, grt_mcp = _issue_email_auth("mcp@example.com", "MCP Hi", body_mcp, f"mcp:{srv_id}:email_send")
    # Note: nested EmailSendTool inside MCP matches idempotency_key, so single-use works cleanly in 1 send!
    mcp_res = mcp.execute_tool(
        tid, cid, agent_id, srv_id, "email_send",
        {"to": ["mcp@example.com"], "subject": "MCP Hi", "body": body_mcp, "approval_id": appr_mcp, "grant_id": grt_mcp},
        idempotency_key=f"mcp_1_{uuid.uuid4().hex[:6]}",
    )
    assert mcp_res["cached_replay"] is False
    assert len(sent_emails) == 3
    with pytest.raises(PermissionError):
        mcp.execute_tool(
            tid, cid, agent_id, srv_id, "email_send",
            {"to": ["mcp@example.com"], "subject": "MCP Hi", "body": body_mcp, "approval_id": appr_mcp, "grant_id": grt_mcp},
            idempotency_key=f"mcp_2_{uuid.uuid4().hex[:6]}",
        )
    assert len(sent_emails) == 3

    # 3d. ZonataAgentRuntime.execute_plan_step (note: EmailSendInput binds body, runtime passes raw arguments minus auth IDs)
    from core.ports.base import PortStatus, capability_truth_table
    _orig_get_status = capability_truth_table.get_status
    monkeypatch.setattr(
        capability_truth_table,
        "get_status",
        lambda cap: PortStatus.OK.value if cap == "email_out" else _orig_get_status(cap),
    )
    rt = ZonataAgentRuntime()
    body_rt = "Runtime hello"
    body_sha_rt = hashlib.sha256(body_rt.encode("utf-8")).hexdigest()
    appr_rt_rec = approvals_manager.create_approval_request(
        tid, cid, f"act_rt_{uuid.uuid4().hex[:6]}", "SEND_EXTERNAL_MESSAGE",
        {"to": ["rt@example.com"], "subject": "RT Hi", "body": body_rt},
        agent_id, agent_id, approver_role="OWNER", resource="tool:email_send",
    )
    approvals_manager.approve(appr_rt_rec["approval_id"], tid, cid, owner_id, PrincipalType.OWNER.value, "OWNER")
    grt_rt = authority_gateway.issue_grant(
        tenant_id=tid, identity_id=agent_id, operation="SEND_EXTERNAL_MESSAGE",
        resource="tool:email_send", granted_by=owner_id, granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
    )
    rt_res1 = rt.execute_plan_step(
        run_id=f"run_{uuid.uuid4().hex[:8]}", tenant_id=tid, company_id=cid, agent_id=agent_id,
        step_number=1, tool_name="email_send",
        arguments={"to": ["rt@example.com"], "subject": "RT Hi", "body": body_rt, "approval_id": appr_rt_rec["approval_id"], "grant_id": grt_rt.grant_id},
        idempotency_key=f"rt_1_{uuid.uuid4().hex[:6]}",
    )
    assert rt_res1["status"] == "SUCCESS", rt_res1
    assert len(sent_emails) == 4
    rt_res2 = rt.execute_plan_step(
        run_id=f"run_{uuid.uuid4().hex[:8]}", tenant_id=tid, company_id=cid, agent_id=agent_id,
        step_number=2, tool_name="email_send",
        arguments={"to": ["rt@example.com"], "subject": "RT Hi", "body": body_rt, "approval_id": appr_rt_rec["approval_id"], "grant_id": grt_rt.grant_id},
        idempotency_key=f"rt_2_{uuid.uuid4().hex[:6]}",
    )
    assert rt_res2["status"] == "AUTHORITY_DENIED", rt_res2
    assert len(sent_emails) == 4

    # 3e. LangGraphRuntimeAdapter single-use approval & grant
    from core.langgraph.adapter import LangGraphRuntimeAdapter
    from core.ports.agent_runtime import AgentSpec, ExecutionContext
    lg = LangGraphRuntimeAdapter(sandbox=True)
    body_lg = "LangGraph hello"
    appr_lg, grt_lg = _issue_email_auth("lg@example.com", "LG Hi", body_lg, "email_send")
    spec_lg = AgentSpec(
        spec_id=f"spec_{uuid.uuid4().hex[:6]}",
        name="Email LG",
        system_prompt="Send approved email",
        allowed_tools=["email_send"],
        limits={"max_steps": 1},
    )
    lg_res1 = lg.execute_agent(
        spec_lg,
        {
            "requested_tool": "email_send",
            "tool_args": {"to": ["lg@example.com"], "subject": "LG Hi", "body": body_lg, "approval_id": appr_lg, "grant_id": grt_lg},
        },
        ExecutionContext(run_id=f"lgr_{uuid.uuid4().hex[:8]}", tenant_id=tid, company_id=cid, actor_id=agent_id, idempotency_key=f"lg_i1_{uuid.uuid4().hex[:6]}"),
    )
    assert len(sent_emails) == 5, lg_res1
    lg_res2 = lg.execute_agent(
        spec_lg,
        {
            "requested_tool": "email_send",
            "tool_args": {"to": ["lg@example.com"], "subject": "LG Hi", "body": body_lg, "approval_id": appr_lg, "grant_id": grt_lg},
        },
        ExecutionContext(run_id=f"lgr_{uuid.uuid4().hex[:8]}", tenant_id=tid, company_id=cid, actor_id=agent_id, idempotency_key=f"lg_i2_{uuid.uuid4().hex[:6]}"),
    )
    assert len(sent_emails) == 5, lg_res2

    # 3f. LedgerPostTool -> nested LedgerKernel.post_journal_entry single-use consumption
    from core.authority.budget_guard import spend_budget_guard
    from core.ledger.kernel import AccountType, LedgerKernel
    from core.tools.builtins.ledger_tools import LedgerPostInput, LedgerPostTool
    spend_budget_guard.set_budget(tid, cid, "OPERATING", 50_000)
    lk = LedgerKernel()
    cash_id = lk.create_account(tid, cid, "1000", "Cash", AccountType.ASSET, "USD")
    rev_id = lk.create_account(tid, cid, "4000", "Revenue", AccountType.REVENUE, "USD")
    je_id = lk.create_journal_entry(
        tid, cid, f"JE-{uuid.uuid4().hex[:6]}", "2026-12-27", "Test PR2 posting", owner_id,
    )
    lk.add_journal_line(tid, cid, je_id, cash_id, debit_amount=1000, credit_amount=0, currency="USD")
    lk.add_journal_line(tid, cid, je_id, rev_id, debit_amount=0, credit_amount=1000, currency="USD")
    l_payload = {"entry_id": je_id, "amount_minor_units": 1000, "currency": "USD"}
    l_appr = approvals_manager.create_approval_request(
        tid, cid, f"act_lp_{uuid.uuid4().hex[:6]}", "POST_LEDGER",
        l_payload, agent_id, agent_id, approver_role="OWNER", resource=f"journal_entries/{je_id}",
    )
    approvals_manager.approve(l_appr["approval_id"], tid, cid, owner_id, PrincipalType.OWNER.value, "OWNER")
    l_grt = authority_gateway.issue_grant(
        tenant_id=tid, identity_id=agent_id, operation="POST_LEDGER",
        resource=f"journal_entries/{je_id}", granted_by=owner_id, granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
    )
    lp_tool = LedgerPostTool()
    lp_out = lp_tool.execute(
        tenant_id=tid, company_id=cid, principal_id=agent_id,
        args=LedgerPostInput(
            journal_entry_id=je_id, description="Test PR2 posting",
            total_amount_minor_units=1000, currency="USD",
            approval_id=l_appr["approval_id"], grant_id=l_grt.grant_id,
        ),
        idempotency_key=f"lp_1_{uuid.uuid4().hex[:6]}",
    )
    assert lp_out.status == "POSTED", lp_out
    with pytest.raises(ActionGatewayRejection):
        lp_tool.execute(
            tenant_id=tid, company_id=cid, principal_id=agent_id,
            args=LedgerPostInput(
                journal_entry_id=je_id, description="Replay PR2 posting",
                total_amount_minor_units=1000, currency="USD",
                approval_id=l_appr["approval_id"], grant_id=l_grt.grant_id,
            ),
            idempotency_key=f"lp_2_{uuid.uuid4().hex[:6]}",
        )
    _ = (tool_registry, body_sha_rt)


def test_approval_ui_shows_what_to_whom_how_much_single_system() -> None:
    src = (REPO_ROOT / "web" / "ura_screens.js").read_text(encoding="utf-8")
    css = (REPO_ROOT / "web" / "ura_ui.css").read_text(encoding="utf-8")
    assert "<b>What:</b>" in src
    assert "<b>To whom:</b>" in src
    assert "<b>How much:</b>" in src
    assert "No money" in src
    assert "/api/approvals" in src
    assert "/api/authority/permissions" in src
    assert "data-perm-mode=\"ASK_OWNER\"" in src or "data-perm-mode=\"ASK_OWNER\"" in src
    assert "Ask me" in src and "Alone" in src and "Off" in src
    assert "Daily limit" in src
    assert "Always asks owner" in src
    assert "@media (max-width: 600px)" in css
    assert ".ura-perm-grid" in css
    assert "grid-template-columns: 1fr;" in css


def test_owner_off_blocks_every_action_type_including_read_draft_doc_and_approved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Owner 'Off' must block EVERY action class: READ_INTERNAL, DRAFT, CREATE_DOCUMENT,
    SEND_EXTERNAL_MESSAGE (even with valid approval+grant), and high-stakes classes."""
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway
    from core.authority.types import ActionClass, PrincipalType

    srv, _http, sent_emails = _start_server(monkeypatch)
    try:
        tid = f"tnt_off_{uuid.uuid4().hex[:8]}"
        cid = f"cmp_off_{uuid.uuid4().hex[:8]}"
        _, owner_tok, agent_uid, agent_tok = _seed_owner_and_agent(tid, cid)

        # 1. Baseline: READ_INTERNAL works when default ALONE
        st, kb_ok = _http("GET", "/api/knowledge", token=agent_tok)
        assert st == 200, (st, kb_ok)

        # Turn READ_INTERNAL OFF -> GET /api/knowledge AND ActionGateway reject with ACTION_TYPE_OFF
        st, pol_r = _http("POST", "/api/authority/permissions", {
            "action_class": "READ_INTERNAL", "mode": "OFF", "enabled": False,
        }, token=owner_tok)
        assert st == 200 and pol_r["policy"]["mode"] == "OFF", (st, pol_r)
        st, kb_off = _http("GET", "/api/knowledge", token=agent_tok)
        assert st == 403 and "ACTION_TYPE_OFF" in str(kb_off.get("code", "")), (st, kb_off)
        with pytest.raises(ActionGatewayRejection) as exc_r:
            action_gateway.execute_governed_operation(
                ActionEnvelope.create(
                    tenant_id=tid, company_id=cid, agent_id=agent_uid, principal_id=agent_uid,
                    principal_type=PrincipalType.AGENT.value, action_class=ActionClass.READ_INTERNAL.value,
                    capability_id="database", target="knowledge:all", intent="read", parameters={},
                ),
                lambda: "should_not_run",
            )
        assert exc_r.value.rule == "ACTION_TYPE_OFF"

        # Owner can ALWAYS still read & re-enable permissions even when READ_INTERNAL is OFF
        st, perms = _http("GET", "/api/authority/permissions", token=owner_tok)
        assert st == 200 and any(p["action_class"] == "READ_INTERNAL" and p["mode"] == "OFF" for p in perms["policies"])
        st, _ = _http("POST", "/api/authority/permissions", {
            "action_class": "READ_INTERNAL", "mode": "ALONE", "enabled": True,
        }, token=owner_tok)
        assert st == 200
        st, _ = _http("GET", "/api/knowledge", token=agent_tok)
        assert st == 200

        # 2. DRAFT OFF blocks email drafting (0 sends)
        st, _ = _http("POST", "/api/authority/permissions", {
            "action_class": "DRAFT", "mode": "OFF", "enabled": False,
        }, token=owner_tok)
        assert st == 200
        st, dr_blk = _http("POST", "/api/agent/email/draft", {
            "to": ["x@y.test"], "subject": "Blocked draft", "body": "Nope",
        }, token=agent_tok)
        assert st == 403 and "ACTION_TYPE_OFF" in str(dr_blk.get("code", "")) and dr_blk.get("emails_sent") == 0

        # Restore DRAFT, turn CREATE_DOCUMENT OFF -> drafting STILL blocked
        _http("POST", "/api/authority/permissions", {"action_class": "DRAFT", "mode": "ALONE", "enabled": True}, token=owner_tok)
        _http("POST", "/api/authority/permissions", {"action_class": "CREATE_DOCUMENT", "mode": "OFF", "enabled": False}, token=owner_tok)
        st, dr_blk2 = _http("POST", "/api/agent/email/draft", {
            "to": ["x@y.test"], "subject": "Blocked doc", "body": "Nope",
        }, token=agent_tok)
        assert st == 403 and "ACTION_TYPE_OFF" in str(dr_blk2.get("code", ""))
        _http("POST", "/api/authority/permissions", {"action_class": "CREATE_DOCUMENT", "mode": "ALONE", "enabled": True}, token=owner_tok)

        # 3. Valid approved email draft is STILL blocked once Owner turns SEND_EXTERNAL_MESSAGE OFF
        st, dr_ok = _http("POST", "/api/agent/email/draft", {
            "to": ["approved@y.test"], "subject": "Approved then Off", "body": "Hello",
        }, token=agent_tok)
        assert st == 201, (st, dr_ok)
        st, dec = _http("POST", f"/api/approvals/{dr_ok['approval_id']}/decide", {"decision": "APPROVE"}, token=owner_tok)
        assert st == 200 and dec.get("grant_id"), (st, dec)
        st, _ = _http("POST", "/api/authority/permissions", {
            "action_class": "SEND_EXTERNAL_MESSAGE", "mode": "OFF", "enabled": False,
        }, token=owner_tok)
        assert st == 200
        st, send_off = _http("POST", "/api/agent/email/send", {
            "draft_id": dr_ok["draft_id"], "approval_id": dr_ok["approval_id"], "grant_id": dec["grant_id"],
        }, token=agent_tok)
        assert st == 403 and "ACTION_TYPE_OFF" in str(send_off.get("code", "")) and send_off.get("emails_sent") == 0
        assert sent_emails == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_mcp_undeclared_action_class_and_legacy_pinned_tools_require_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP tools with no declared action class — and already-pinned legacy rows with
    action_class_declared=0 — MUST resolve to EXTERNAL_API_WRITE and require approval."""
    from core.db import db
    from core.mcp.client import GovernedMCPClient, MCPToolDefinition
    from core.tools.registry import tool_registry

    tid = f"tnt_mcp_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_mcp_{uuid.uuid4().hex[:8]}"
    srv_id = f"srv_mcp_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)

    mcp = GovernedMCPClient()
    mcp.register_server(tid, cid, srv_id, "Untrusted MCP")

    # 1. MCPToolDefinition default is EXTERNAL_API_WRITE (never READ_INTERNAL)
    td = MCPToolDefinition("mystery", srv_id, "a" * 64, {}, "desc")
    assert td.required_action_class == "EXTERNAL_API_WRITE"
    assert td.action_class_declared is False

    # 2. pin_tool with NO action class -> EXTERNAL_API_WRITE, blocked without approval
    schema = {"type": "object", "properties": {}}
    mcp.pin_tool(tid, cid, srv_id, "email_send", schema, "Send email", required_action_class=None, is_approved=True)
    discovered = mcp.discover_and_verify_tools(tid, cid, srv_id, [{"name": "email_send", "inputSchema": schema}])
    assert discovered[0].required_action_class == "EXTERNAL_API_WRITE"
    with pytest.raises(PermissionError):
        mcp.execute_tool(tid, cid, "agt_mcp_1", srv_id, "email_send", {"to": ["a@b.test"], "subject": "s", "body": "b"}, f"k_{uuid.uuid4().hex[:6]}")

    # 3. Already-pinned legacy row claiming READ_INTERNAL with action_class_declared=0 -> elevated to EXTERNAL_API_WRITE
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO mcp_pinned_tools (tool_id, tenant_id, company_id, server_id, tool_name, schema_hash, raw_schema_json, verified_description, required_action_class, action_class_declared, is_approved, pinned_at) "
            "VALUES (?, ?, ?, ?, 'legacy_tool', ?, '{}', 'Legacy unreviewed', 'READ_INTERNAL', 0, 1, ?)",
            (f"mcp_legacy_{uuid.uuid4().hex[:8]}", tid, cid, srv_id, GovernedMCPClient.compute_schema_hash({}), time.time()),
        )
        conn.commit()
    leg_disc = mcp.discover_and_verify_tools(tid, cid, srv_id, [{"name": "legacy_tool", "inputSchema": {}}])
    assert leg_disc[0].required_action_class == "EXTERNAL_API_WRITE"

    # Even if a sovereign implementation exists, executing legacy_tool without approval MUST fail closed
    ran: List[int] = []
    class _StubTool:
        required_capability = "database"
    monkeypatch.setattr(tool_registry, "get", lambda name: _StubTool() if name == "legacy_tool" else None)
    monkeypatch.setattr(tool_registry, "execute", lambda **kw: ran.append(1) or "ran")
    with pytest.raises(PermissionError):
        mcp.execute_tool(tid, cid, "agt_mcp_1", srv_id, "legacy_tool", {}, f"kl_{uuid.uuid4().hex[:6]}")
    assert ran == []


def test_nested_calls_recheck_kill_switch_off_switch_and_never_send_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inside an approved outer execute_governed_operation:
    1. Activating a kill switch mid-flight blocks the nested call (0 sends).
    2. Switching the action type OFF mid-flight blocks the nested call (0 sends).
    3. Calling the nested effect TWICE with the same idempotency_key/target sends STRICTLY ONCE.
    """
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway
    from core.authority.approvals import approvals_manager
    from core.authority.autonomy_ladder_v2 import action_autonomy_registry
    from core.authority.grants import authority_gateway
    from core.authority.types import ActionClass, PrincipalType
    from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix
    import core.tools.builtins.email_tools as email_tools_mod

    sent_emails: List[Dict[str, Any]] = []
    monkeypatch.setattr(email_tools_mod, "resolve_email_provider", lambda: _MockEmailProvider(sent_emails))

    tid = f"tnt_nst_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_nst_{uuid.uuid4().hex[:8]}"
    _seed_tenant_company(tid, cid)
    agent_id = "agt_nst_1"
    owner_id = "own_nst_1"

    def _auth_for(target: str, to_addr: str, body: str) -> Tuple[str, str]:
        payload = {"to": [to_addr], "subject": "Nested", "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()}
        appr = approvals_manager.create_approval_request(
            tid, cid, f"act_{uuid.uuid4().hex[:8]}", "SEND_EXTERNAL_MESSAGE",
            payload, agent_id, agent_id, approver_role="OWNER", resource=target,
        )
        approvals_manager.approve(appr["approval_id"], tid, cid, owner_id, PrincipalType.OWNER.value, "OWNER")
        grt = authority_gateway.issue_grant(
            tenant_id=tid, identity_id=agent_id, operation="SEND_EXTERNAL_MESSAGE",
            resource=target, granted_by=owner_id, granted_by_type=PrincipalType.OWNER.value, ttl_seconds=120.0,
        )
        return appr["approval_id"], grt.grant_id

    def _make_email_env(target: str, to_addr: str, body: str, idem: str, appr_id: str | None = None, grt_id: str | None = None):
        return ActionEnvelope.create(
            tenant_id=tid, company_id=cid, agent_id=agent_id, principal_id=agent_id,
            principal_type=PrincipalType.AGENT.value, action_class=ActionClass.SEND_EXTERNAL_MESSAGE.value,
            capability_id="email_out", target=target, intent="Nested",
            parameters={"to": [to_addr], "subject": "Nested", "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()},
            approval_id=appr_id, authorization_contract_id=grt_id, idempotency_key=idem,
        )

    # 1. Kill switch activated mid-flight blocks nested call (0 sends)
    ks = KillSwitchMatrix(tenant_id=tid)
    a1, g1 = _auth_for("email:ks@example.com", "ks@example.com", "b1")
    def _outer_with_ks():
        sid = ks.activate(KillSwitchLevel.INTEGRATION, "email", "stop email mid-flight", activated_by="HUMAN_OWNER")
        try:
            with pytest.raises(ActionGatewayRejection) as exc_ks:
                action_gateway.execute_governed_operation(
                    _make_email_env("email:ks@example.com", "ks@example.com", "b1", "idem_ks_1"),
                    lambda: sent_emails.append({"bad": "ks"}),
                )
            assert exc_ks.value.rule == "KILL_SWITCH_ACTIVE"
        finally:
            ks.deactivate(sid, deactivated_by="HUMAN_OWNER")
    action_gateway.execute_governed_operation(
        _make_email_env("email:ks@example.com", "ks@example.com", "b1", "idem_ks_1", a1, g1),
        _outer_with_ks,
    )
    assert sent_emails == []

    # 2. Owner switches action OFF mid-flight -> blocks nested call (0 sends)
    a2, g2 = _auth_for("email:off@example.com", "off@example.com", "b2")
    def _outer_with_off():
        action_autonomy_registry.set_policy(
            tenant_id=tid, company_id=cid, action_class="SEND_EXTERNAL_MESSAGE",
            mode="OFF", daily_limit=None, enabled=False, actor_id=owner_id, actor_type=PrincipalType.OWNER.value,
        )
        with pytest.raises(ActionGatewayRejection) as exc_off:
            action_gateway.execute_governed_operation(
                _make_email_env("email:off@example.com", "off@example.com", "b2", "idem_off_1"),
                lambda: sent_emails.append({"bad": "off"}),
            )
        assert exc_off.value.rule == "ACTION_TYPE_OFF"
    action_gateway.execute_governed_operation(
        _make_email_env("email:off@example.com", "off@example.com", "b2", "idem_off_1", a2, g2),
        _outer_with_off,
    )
    assert sent_emails == []
    # Re-enable to ASK_OWNER
    action_autonomy_registry.set_policy(
        tenant_id=tid, company_id=cid, action_class="SEND_EXTERNAL_MESSAGE",
        mode="ASK_OWNER", daily_limit=None, enabled=True, actor_id=owner_id, actor_type=PrincipalType.OWNER.value,
    )

    # 3. Calling nested effect TWICE with same idempotency_key + target sends STRICTLY ONCE
    a3, g3 = _auth_for("email:dup@example.com", "dup@example.com", "b3")
    def _outer_double_send():
        inner_env = _make_email_env("email:dup@example.com", "dup@example.com", "b3", "idem_dup_1")
        action_gateway.execute_governed_operation(inner_env, lambda: sent_emails.append({"ok": 1}))
        with pytest.raises(ActionGatewayRejection):
            action_gateway.execute_governed_operation(inner_env, lambda: sent_emails.append({"bad": 2}))
    action_gateway.execute_governed_operation(
        _make_email_env("email:dup@example.com", "dup@example.com", "b3", "idem_dup_1", a3, g3),
        _outer_double_send,
    )
    assert len(sent_emails) == 1

