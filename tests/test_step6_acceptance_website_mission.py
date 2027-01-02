"""Step 6 Acceptance Mission (labelled CI, test approval labelled TEST — never owner approval).

Executes the full website opportunity mission end-to-end:
  1. Research opportunity (persisted mission step, budget tracked)
  2. Plan website (structured pages + expected version)
  3. Build in isolated sandbox (workspace-bounded; container --network=none when engine present)
  4. Test artifacts (HTML structure + SHA-256 checksum)
  5. Preview (local HTTP preview server verified via pinned_http_request)
  6. Governance gate: deploy BLOCKED without approval -> TEST-labelled approval issued -> replay BLOCKED
  7. Test deploy (single-use grant + atomic copy + live served HTTP endpoint)
  8. Worker restart survival (fresh coordinator replays idempotent deploy -> deploy_count == 1, 0 duplicates)
  9. Independent empirical verification (HTTP read-back of /, /about, /healthz + version match)
 10. EvidenceLedger Merkle seal + versioned Playbook + cost/outcome summary (labelled CI)

Note: Render staging remains BLOCKED; this test proves CI qualification only.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import pathlib
import shutil
import tempfile
import threading
import time
import uuid
from functools import partial

import pytest


def _start_static_server(root_dir: pathlib.Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(root_dir))
    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root_dir), **kwargs)
        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, int(srv.server_address[1])


def _seed_tenant_company(db, tid: str, cid: str) -> None:
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            "INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (tid, f"CI Acceptance {tid}", now),
        )
        conn.execute(
            "INSERT INTO companies (company_id, tenant_id, name, industry, company_type, created_at) "
            "VALUES (?, ?, ?, 'SaaS', 'TEST', ?) ON CONFLICT DO NOTHING",
            (cid, tid, f"CI Acceptance Co {cid}", now),
        )
        conn.commit()


def test_step6_acceptance_website_mission_survives_restart_zero_duplicates(monkeypatch):
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway
    from core.authority.approvals import approvals_manager
    from core.authority.grants import authority_gateway
    from core.coworker.decision_router import CoworkerDecisionRouter
    from core.db import db
    from core.evidence_ledger import EvidenceLedger
    from core.models import PhysicalVerification
    from core.net_safety import pinned_http_request
    from core.universal_terminal.runtime_adapters import ContainerRuntimeAdapter
    from core.work.missions import DurableMissionCoordinator

    acceptance_label = os.environ.get("ZONATA_ACCEPTANCE_LABEL", "LOCAL")
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="zonata-s6-accept-"))
    workspace = tmpdir / "build_ws"
    deploy_dir = tmpdir / "deploy_live"
    workspace.mkdir(parents=True)
    deploy_dir.mkdir(parents=True)
    ledger_path = tmpdir / "evidence_ledger.jsonl"

    monkeypatch.setenv("ZONATA_ENV", "test")
    monkeypatch.setenv("ZONATA_TEST_MODE", "1")
    if os.environ.get("ZONATA_DB_DIALECT") != "postgresql":
        monkeypatch.setenv("ZONATA_DB_DIALECT", "sqlite")
        monkeypatch.setenv("ZONATA_DB_PATH", str(tmpdir / "accept.db"))
        monkeypatch.delenv("DATABASE_URL", raising=False)
        db._init_db()

    tid = f"tnt_s6_{uuid.uuid4().hex[:8]}"
    cid = f"cmp_s6_{uuid.uuid4().hex[:8]}"
    owner_id = f"owner_test_{uuid.uuid4().hex[:6]}"
    agent_id = f"agent_coworker_{uuid.uuid4().hex[:6]}"
    _seed_tenant_company(db, tid, cid)

    coord = DurableMissionCoordinator(persist=True)
    mission = coord.create_mission(
        tenant_id=tid,
        company_id=cid,
        objective="Research opportunity, build static website in isolation, preview, TEST-approve, deploy, verify",
        requester_id=agent_id,
        owner_id=owner_id,
        budget_minor=500,
    )
    mid = mission.mission_id

    # Stage 1: Research opportunity (idempotent step, cost recorded)
    research, r_ran = coord.execute_step_idempotent(
        mid, tenant_id=tid, company_id=cid, step_key="research",
        idempotency_key=f"{mid}:research",
        effect_fn=lambda: {
            "opportunity": "Automated local service booking landing page",
            "source_label": acceptance_label,
            "cost_usd": 0.0,
        },
    )
    assert r_ran is True and research["opportunity"]

    # Stage 2: Plan website
    plan, p_ran = coord.execute_step_idempotent(
        mid, tenant_id=tid, company_id=cid, step_key="plan",
        idempotency_key=f"{mid}:plan",
        effect_fn=lambda: {
            "site_title": "ZONATA CI Acceptance Site",
            "version": "1.0.0-ci",
            "pages": ["index.html", "about.html", "healthz.json"],
            "cost_usd": 0.0,
        },
    )
    assert p_ran is True and len(plan["pages"]) == 3

    # Stage 3: Build in isolated sandbox (real ContainerRuntimeAdapter when engine present)
    build_adapter = ContainerRuntimeAdapter()
    detected_engine = build_adapter._detect_engine()
    if detected_engine is None:
        monkeypatch.setenv("ZONATA_ALLOW_HOST_SHELL", "1")
    build_cmd = (
        "cat > index.html << 'EOF'\n<!doctype html><html><title>ZONATA CI Acceptance Site</title>"
        "<body><h1>ZONATA Website Built</h1><a href='/about.html'>About</a></body></html>\nEOF\n"
        "cat > about.html << 'EOF'\n<!doctype html><html><body><h2>About ZONATA</h2></body></html>\nEOF\n"
        "cat > healthz.json << 'EOF'\n{\"status\":\"ok\",\"version\":\"1.0.0-ci\"}\nEOF\n"
    )
    build_res, b_ran = coord.execute_step_idempotent(
        mid, tenant_id=tid, company_id=cid, step_key="build",
        idempotency_key=f"{mid}:build",
        effect_fn=lambda: build_adapter.execute_command(mid, build_cmd, str(workspace), timeout_sec=30.0),
    )
    assert b_ran is True and build_res["exit_code"] == 0, build_res

    # Stage 4: Test built artifacts (existence + SHA-256 digest)
    artifact_hashes = {}
    for fname in plan["pages"]:
        fpath = workspace / fname
        assert fpath.is_file(), f"Missing built artifact: {fname}"
        artifact_hashes[fname] = hashlib.sha256(fpath.read_bytes()).hexdigest()
    assert "ZONATA Website Built" in (workspace / "index.html").read_text(encoding="utf-8")

    # Stage 5: Preview server verified over real loopback HTTP
    preview_srv, preview_port = _start_static_server(workspace)
    try:
        code, _hdrs, raw = pinned_http_request(
            f"http://127.0.0.1:{preview_port}/index.html",
            allow_loopback=True, timeout=5.0,
        )
        assert code == 200 and b"ZONATA Website Built" in raw
    finally:
        preview_srv.shutdown()

    # Stage 6: Governance gate — deploy WITHOUT approval/grant MUST BE BLOCKED
    deploy_counter = {"count": 0}
    target_res = f"deploy:{mid}"
    now = time.time()
    unauth_env = ActionEnvelope(
        action_id=f"act_unauth_{uuid.uuid4().hex[:8]}",
        tenant_id=tid, company_id=cid, mission_id=mid, workflow_id="step6_acceptance",
        agent_id=agent_id, parent_agent_id=None, capability_id="internal.deploy_preview",
        target=target_res, intent="Deploy preview website without approval",
        parameters_hash="", risk_class="MEDIUM", authorization_contract_id=None,
        approval_id=None, credential_handle=None, idempotency_key=f"{mid}:deploy:unauth",
        deadline=now + 30.0, parent_action_id=None, causality_id=mid,
        created_at=now, expires_at=now + 30.0,
        parameters={"version": plan["version"], "label": "TEST"},
        action_class="EXTERNAL_API_WRITE", principal_type="AGENT", principal_id=agent_id,
    )
    with pytest.raises(ActionGatewayRejection):
        action_gateway.execute_governed_operation(
            unauth_env, lambda: deploy_counter.__setitem__("count", deploy_counter["count"] + 1)
        )
    assert deploy_counter["count"] == 0, "Deploy executed without authorization!"

    # Issue REAL TEST-labelled approval & single-use grant (EXPLICITLY TEST, NEVER OWNER APPROVAL)
    appr_rec = approvals_manager.create_approval_request(
        tenant_id=tid, company_id=cid, action_id=f"act_dep_{mid[:8]}",
        action_class="EXTERNAL_API_WRITE",
        payload={"version": plan["version"], "label": "TEST"},
        requester_id=agent_id, maker_id=agent_id,
        approver_role="OWNER", resource=target_res,
    )
    appr_id = appr_rec["approval_id"]
    dec_res = approvals_manager.approve(
        appr_id, tenant_id=tid, company_id=cid,
        approver_id=owner_id, approver_type="HUMAN", approver_role="OWNER",
        decision_reason="TEST CI approval only (not real owner signature)",
    )
    assert dec_res["status"] == "APPROVED"
    grant = authority_gateway.issue_grant(
        tenant_id=tid, identity_id=agent_id, operation="EXTERNAL_API_WRITE",
        resource=target_res, granted_by=owner_id, granted_by_type="OWNER", ttl_seconds=120.0,
    )

    # Stage 7: Governed test deploy via ActionGateway + durable idempotency
    def _do_deploy():
        def _copy_effect():
            deploy_counter["count"] += 1
            for fname in plan["pages"]:
                shutil.copy2(workspace / fname, deploy_dir / fname)
            return {"deployed_version": plan["version"], "deploy_count": deploy_counter["count"], "approval_label": "TEST"}

        env_ok = ActionEnvelope(
            action_id=f"act_dep_{mid[:8]}",
            tenant_id=tid, company_id=cid, mission_id=mid, workflow_id="step6_acceptance",
            agent_id=agent_id, parent_agent_id=None, capability_id="internal.deploy_preview",
            target=target_res, intent="Deploy preview website after TEST approval",
            parameters_hash="", risk_class="MEDIUM", authorization_contract_id=grant.grant_id,
            approval_id=appr_id, credential_handle=None, idempotency_key=f"{mid}:deploy",
            deadline=time.time() + 30.0, parent_action_id=None, causality_id=mid,
            created_at=time.time(), expires_at=time.time() + 30.0,
            parameters={"version": plan["version"], "label": "TEST"},
            action_class="EXTERNAL_API_WRITE", principal_type="AGENT", principal_id=agent_id,
        )
        return action_gateway.execute_governed_operation(env_ok, _copy_effect)

    dep_res, d_ran = coord.execute_step_idempotent(
        mid, tenant_id=tid, company_id=cid, step_key="deploy",
        idempotency_key=f"{mid}:deploy", effect_fn=_do_deploy,
    )
    assert d_ran is True and dep_res["deploy_count"] == 1

    # Stage 8: Worker restart survival — fresh coordinator replays deploy -> 0 duplicate deploys!
    coord_restarted = DurableMissionCoordinator(persist=True)
    dep_replay, d_replay_ran = coord_restarted.execute_step_idempotent(
        mid, tenant_id=tid, company_id=cid, step_key="deploy",
        idempotency_key=f"{mid}:deploy", effect_fn=_do_deploy,
    )
    assert d_replay_ran is False and deploy_counter["count"] == 1
    assert dep_replay["deployed_version"] == "1.0.0-ci"

    # Reusing the single-use approval MUST be rejected
    replay_env = ActionEnvelope(
        action_id=f"act_replay_{uuid.uuid4().hex[:8]}",
        tenant_id=tid, company_id=cid, mission_id=mid, workflow_id="step6_acceptance",
        agent_id=agent_id, parent_agent_id=None, capability_id="internal.deploy_preview",
        target=target_res, intent="Replay approval attempt",
        parameters_hash="", risk_class="MEDIUM", authorization_contract_id=grant.grant_id,
        approval_id=appr_id, credential_handle=None, idempotency_key=f"{mid}:deploy:replay",
        deadline=time.time() + 30.0, parent_action_id=None, causality_id=mid,
        created_at=time.time(), expires_at=time.time() + 30.0,
        parameters={"version": plan["version"], "label": "TEST"},
        action_class="EXTERNAL_API_WRITE", principal_type="AGENT", principal_id=agent_id,
    )
    with pytest.raises(ActionGatewayRejection):
        action_gateway.execute_governed_operation(
            replay_env, lambda: deploy_counter.__setitem__("count", deploy_counter["count"] + 1)
        )
    assert deploy_counter["count"] == 1

    # Stage 9: Independent empirical HTTP + SHA-256 verification
    live_srv, live_port = _start_static_server(deploy_dir)
    try:
        for fname in ("index.html", "about.html", "healthz.json"):
            c_v, _h_v, b_v = pinned_http_request(f"http://127.0.0.1:{live_port}/{fname}", allow_loopback=True, timeout=5.0)
            assert c_v == 200, f"{fname} returned {c_v}"
            assert hashlib.sha256(b_v).hexdigest() == artifact_hashes[fname]
        health_payload = json.loads((deploy_dir / "healthz.json").read_text(encoding="utf-8"))
        assert health_payload["status"] == "ok" and health_payload["version"] == "1.0.0-ci"
    finally:
        live_srv.shutdown()

    # Stage 10: EvidenceLedger Merkle seal + Playbook + final outcome report
    ledger = EvidenceLedger(str(ledger_path))
    pkg = ledger.seal_evidence(
        action_id=f"act_accept_{mid[:8]}",
        mission_id=mid,
        agent_id=agent_id,
        verifications=[
            PhysicalVerification(
                check_type="http_site_and_sha256",
                target_path=f"deploy:{mid}",
                expected_val="1.0.0-ci",
                actual_val=health_payload["version"],
                verified=True,
                details=f"label={acceptance_label} approval=TEST engine={detected_engine or 'dev_host_fallback'}",
            )
        ],
        metadata={
            "classification": "TEST",
            "acceptance_label": acceptance_label,
            "approval_label": "TEST",
            "sandbox_engine": detected_engine or "dev_host_fallback",
            "deploy_count": deploy_counter["count"],
            "total_cost_usd": 0.0,
            "staging_status": "BLOCKED",
        },
    )
    assert pkg.sha256_digest and ledger.verify_ledger_integrity() is True

    pb = CoworkerDecisionRouter().save_verified_playbook(
        tenant_id=tid, capability="website.build_deploy_verify",
        method="cli", steps=["research", "plan", "build", "test", "preview", "approve_TEST", "deploy", "verify"],
        verified=True,
    )
    assert pb.version == 1 and pb.verified is True

    coord_restarted.update_mission(
        mid, tenant_id=tid, execution_state="COMPLETED",
        verification_state="VERIFIED",
        outcome={
            "label": acceptance_label,
            "approval_label": "TEST",
            "deploy_count": deploy_counter["count"],
            "evidence_digest": pkg.sha256_digest,
            "playbook_id": pb.playbook_id,
            "total_cost_usd": 0.0,
            "staging_status": "BLOCKED",
        },
    )
    final = coord_restarted.get_mission(mid, tenant_id=tid)
    assert final is not None and final.execution_state == "COMPLETED" and final.verification_state == "VERIFIED"
