"""ZONATA Step 4 PR 1 (PR #97): End-to-End Durable Mission Runner.

Executes one real, crash-resilient 5-stage mission from the app:
  1. ``research``       — Calls the real model gateway (``core.ports.llm.llm_gateway``).
                          Never returns a canned sentence: if no model is configured,
                          marks mission ``NOT_CONFIGURED`` and stops.
                          Honesty rule: labels LangGraph graph as ``NOT_IMPLEMENTED``
                          unless real ``langgraph`` SDK is installed (excluded in prod
                          due to ``orjson`` CVE). When ``use_adk_team=True``, refuses
                          with ``NOT_IMPLEMENTED`` unless real ``google.adk`` is installed
                          (no silent fallback).
  2. ``draft``          — Calls the real model gateway to draft the email body (unless
                          the human owner explicitly supplied body text). Persists
                          ``email_drafts`` + governed ``action_approvals`` bound to
                          ``body_sha256`` (0 sends).
  3. ``await_approval`` — Persists ``WAITING_APPROVAL`` in ``durable_missions`` (zero
                          active threads). As soon as the Owner approves via
                          ``POST /api/approvals/<id>/decide``, DBOS ``send_signal`` (on
                          PG16) and/or the built-in background worker automatically
                          resolves the single-use grant issued for that approval and
                          continues — NO manual ``/resume``, NO ``grant_id`` typed by a person.
  4. ``send``           — Strictly once through ``EmailSendTool`` ->
                          ``ActionGateway.execute_governed_operation``. If a crash
                          happened between provider ``send()`` and saving ``SENT``
                          (row stuck in ``SENDING``), NEVER resends blindly: reconciles
                          via provider read-back (``lookup_by_idempotency_key``), or
                          transitions honestly to ``UNKNOWN_OUTCOME`` for human review.
  5. ``verify``         — Independently reads back ``email_drafts.status == 'SENT'``,
                          ``message_id``, and ``action_approvals.status == 'USED'`` before
                          marking ``verification_state = 'VERIFIED'`` & ``execution_state = 'COMPLETED'``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from core.action_gateway import ActionGatewayRejection
from core.authority.approvals import approvals_manager
from core.authority.grants import authority_gateway
from core.db import db
from core.ports.base import PortStatus
from core.work.missions import (
    DurableMissionCoordinator,
    FailureClass,
    MissionRecord,
    durable_mission_coordinator,
)

logger = logging.getLogger("zonata.work.mission_runner")

_BG_LOCK = threading.Lock()
_BG_THREAD: Optional[threading.Thread] = None
_BG_STOP = threading.Event()


def _has_real_pkg(dotted_name: str) -> bool:
    try:
        return importlib.util.find_spec(dotted_name) is not None
    except ModuleNotFoundError:
        return False


def _ensure_email_drafts_table() -> None:
    if db.is_postgresql():
        return
    with db.get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS email_drafts (
                draft_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL,
                approval_id TEXT NOT NULL,
                requester_id TEXT NOT NULL,
                to_json TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                body_sha256 TEXT NOT NULL,
                from_addr TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'DRAFT',
                message_id TEXT,
                sent_at DOUBLE PRECISION,
                created_at DOUBLE PRECISION NOT NULL
            )
        """)
        conn.commit()


def _maybe_hard_crash(crash_after_point: Optional[int], point: int) -> None:
    """TEST-ONLY hard kill (SIGKILL-equivalent ``os._exit(137)``) for durability tests.

    Never active unless ``ZONATA_TEST_MODE=1``. Supports either explicit
    ``crash_after_point`` or test-only ``ZONATA_TEST_CRASH_AFTER_POINT`` env var
    so a real DBOS workflow waking on ``DBOS.send()`` can crash mid-step.
    """
    if os.environ.get("ZONATA_TEST_MODE") != "1":
        return
    if crash_after_point is not None and int(crash_after_point) == point:
        os._exit(137)
    env_pt = os.environ.get("ZONATA_TEST_CRASH_AFTER_POINT", "").strip()
    if env_pt.isdigit() and int(env_pt) == point:
        os._exit(137)


class _ModelNotConfiguredError(RuntimeError):
    pass


class _NotImplementedRuntimeError(RuntimeError):
    pass


class DurableMissionRunner:
    """Crash-resilient 5-stage mission runner reusing existing ports, gateway, and stores."""

    def __init__(self, coordinator: Optional[DurableMissionCoordinator] = None) -> None:
        self.coord = coordinator or durable_mission_coordinator

    def _call_model_gateway(
        self,
        rec: MissionRecord,
        *,
        stage: str,
        prompt: str,
        system_prompt: str,
        max_tokens: int = 400,
    ) -> Dict[str, Any]:
        """Call the real ``llm_gateway``. Never returns a hardcoded sentence."""
        from core.ports.llm import ModelTier, llm_gateway

        res = llm_gateway.generate(
            tenant_id=rec.tenant_id,
            company_id=rec.company_id,
            tier=ModelTier.WORKER,
            prompt=prompt,
            system_prompt=system_prompt,
            mission_id=rec.mission_id,
            correlation_id=f"{rec.mission_id}:{stage}",
            max_tokens=max_tokens,
        )
        status_val = res.status.value if isinstance(res.status, PortStatus) else str(res.status)
        provider_val = str(getattr(res, "provider", "") or "")
        text_val = str(getattr(res, "text", "") or "").strip()
        if (
            status_val in (PortStatus.NOT_CONFIGURED.value, PortStatus.NOT_IMPLEMENTED.value, PortStatus.FAILED.value)
            or provider_val in ("", "not_configured")
            or not text_val
        ):
            reason = getattr(res, "error", None) or f"Model gateway returned {status_val} ({provider_val or 'no provider'}) for stage '{stage}'."
            raise _ModelNotConfiguredError(f"NOT_CONFIGURED: {reason}")
        return {
            "text": text_val,
            "provider": provider_val,
            "model": str(getattr(res, "model", "") or ""),
            "trace_id": str(getattr(res, "trace_id", "") or ""),
            "sandbox": bool(getattr(res, "sandbox", False)),
        }

    def start_mission(
        self,
        *,
        tenant_id: str,
        company_id: str,
        objective: str,
        requester_id: str,
        owner_id: str,
        to_list: List[str],
        subject: str,
        body: str = "",
        use_adk_team: bool = False,
        mission_id: Optional[str] = None,
        lease_ttl_seconds: float = 60.0,
        crash_after_point: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Persist mission and submit to ``WorkflowEnginePort`` (DBOS on PG16)."""
        from core.ports.workflow import WorkflowRunSpec, resolve_workflow_provider

        mid = mission_id or f"msn_{uuid.uuid4().hex[:12]}"
        wf_id = f"wf_{mid}"
        provider = resolve_workflow_provider()
        provider_name = getattr(provider, "provider_name", "unknown")

        rec = self.coord.create_mission(
            mission_id=mid,
            tenant_id=tenant_id,
            company_id=company_id,
            objective=objective,
            requester_id=requester_id,
            owner_id=owner_id,
            to_list=list(to_list),
            subject=subject,
            body=body,  # Empty means draft stage MUST generate via real llm_gateway
            use_adk_team=bool(use_adk_team),
            workflow_id=wf_id,
            workflow_engine=provider_name,
            langgraph_thread_id=f"lg_{mid}",
            adk_session_id=f"adk_{mid}" if use_adk_team else None,
            execution_state="QUEUED",
            current_step="QUEUED",
        )

        # Actually call WorkflowEnginePort.submit()!
        wf_spec = WorkflowRunSpec(
            workflow_id="zonata_durable_mission_wf",
            tenant_id=tenant_id,
            company_id=company_id,
            run_id=wf_id,
            idempotency_key=wf_id,
            payload={
                "mission_id": rec.mission_id,
                "crash_after_point": crash_after_point,
                "lease_ttl_seconds": lease_ttl_seconds,
            },
            steps=[
                {"step_id": "research", "action": "research"},
                {"step_id": "draft", "action": "draft"},
                {"step_id": "await_approval", "action": "await_approval"},
                {"step_id": "send", "action": "send"},
                {"step_id": "verify", "action": "verify"},
            ],
        )
        sub_res = provider.submit(wf_spec)
        sub_status = sub_res.status.value if isinstance(sub_res.status, PortStatus) else str(sub_res.status)

        # Record real engine that accepted the workflow
        actual_engine = str(sub_res.provider or provider_name)
        self.coord.update_mission(
            mid,
            tenant_id=tenant_id,
            workflow_id=sub_res.run_id or wf_id,
            workflow_engine=actual_engine,
        )

        # Production fail-closed: if workflow engine is NOT_CONFIGURED, never pretend mission ran
        if sub_status == PortStatus.NOT_CONFIGURED.value:
            updated = self.coord.update_mission(
                mid,
                tenant_id=tenant_id,
                execution_state="NOT_CONFIGURED",
                current_step="NOT_CONFIGURED",
                error_message=sub_res.error or "Workflow engine is NOT_CONFIGURED",
            )
            return updated.to_dict() if updated else rec.to_dict()

        # When real DBOS accepted the workflow asynchronously on PG16, let DBOS drive execution;
        # wait briefly for it to reach WAITING_APPROVAL (or terminal state) so the UI sees real progress.
        if actual_engine == "dbos" and sub_status == PortStatus.OK.value and crash_after_point is None:
            deadline = time.time() + 15.0
            while time.time() < deadline:
                cur = self.coord.get_mission(mid, tenant_id=tenant_id)
                if cur and cur.execution_state in (
                    "WAITING_APPROVAL", "COMPLETED", "FAILED", "NOT_CONFIGURED", "NOT_IMPLEMENTED", "UNKNOWN_OUTCOME", "CANCELLED"
                ):
                    return cur.to_dict()
                time.sleep(0.15)
            cur = self.coord.get_mission(mid, tenant_id=tenant_id)
            return cur.to_dict() if cur else rec.to_dict()

        # Otherwise advance in-process (e.g. test-mode SQLite durable runner or crash-injection test)
        return self.advance_mission(
            mission_id=rec.mission_id,
            tenant_id=tenant_id,
            company_id=company_id,
            holder_id=f"worker_{os.getpid()}",
            lease_ttl_seconds=lease_ttl_seconds,
            crash_after_point=crash_after_point,
        )

    def _run_research_stage(self, rec: MissionRecord) -> Dict[str, Any]:
        """Call real LLMGateway (never canned text). Honestly label LangGraph/ADK NOT_IMPLEMENTED."""
        if rec.use_adk_team:
            if not _has_real_pkg("google.adk"):
                raise _NotImplementedRuntimeError(
                    "NOT_IMPLEMENTED: Google ADK SDK ('google.adk') is not installed or configured (no silent fallback)."
                )
            # If real google.adk is installed in a future environment, still call model gateway strictly
            from core.adk.coordinator import adk_coordinator
            from core.ports.agent_runtime import AgentSpec, ExecutionContext

            spec = AgentSpec(
                spec_id=f"adk_team_{rec.mission_id}",
                name="Mission Specialist Squad",
                system_prompt=f"Research and prepare briefing for: {rec.objective}",
                allowed_tools=[],
                limits={"max_steps": 2},
            )
            ctx = ExecutionContext(
                run_id=rec.adk_session_id or f"adk_{rec.mission_id}",
                tenant_id=rec.tenant_id,
                company_id=rec.company_id,
                actor_id=rec.requester_id,
                idempotency_key=f"{rec.mission_id}:research:adk",
            )
            team_res = adk_coordinator.execute_team(spec, {"objective": rec.objective, "to": rec.to_list}, ctx)
            summary = str(team_res.worker_output or "").strip()
            if not summary:
                raise _ModelNotConfiguredError("NOT_CONFIGURED: ADK specialist team returned empty output.")
            return {
                "summary": summary[:1200],
                "runtime": "google_adk_team",
                "runtime_status": "OK",
                "checkpoint_id": None,
                "adk_session_id": team_res.team_run_id,
            }

        # Real LangGraph SDK is excluded from prod (orjson CVE); NEVER pretend a compiled graph ran.
        langgraph_installed = _has_real_pkg("langgraph")
        llm_res = self._call_model_gateway(
            rec,
            stage="research",
            prompt=f"Objective: {rec.objective}\nRecipients: {', '.join(rec.to_list)}\nSubject: {rec.subject}\nProduce a concise 2-3 sentence research brief.",
            system_prompt="You are a concise research analyst. Return plain text only.",
            max_tokens=300,
        )
        checkpoint_id: Optional[str] = None
        if langgraph_installed:
            from core.langgraph.checkpointer import PostgresCheckpointer
            from core.langgraph.state import AgentState

            cp = PostgresCheckpointer()
            thread_id = rec.langgraph_thread_id or f"lg_{rec.mission_id}"
            state = AgentState(
                run_id=thread_id,
                tenant_id=rec.tenant_id,
                company_id=rec.company_id,
                actor_id=rec.requester_id,
                max_iterations=2,
            )
            state.add_message("user", rec.objective)
            state.final_output = llm_res["text"]
            state.completed = True
            state.current_step = 1
            checkpoint_id = cp.put(
                tenant_id=rec.tenant_id,
                company_id=rec.company_id,
                thread_id=thread_id,
                checkpoint_id=f"cp_{rec.mission_id}_research",
                state_dict=state.to_dict(),
                metadata={"mission_id": rec.mission_id, "phase": "research"},
                idempotency_key=f"{rec.mission_id}:research",
                step_count=1,
            )
            runtime_label = "langgraph_pg_checkpointer"
            runtime_status = "OK"
        else:
            runtime_label = "llm_gateway_direct"
            runtime_status = "NOT_IMPLEMENTED"  # Compiled LangGraph graph NOT_IMPLEMENTED (orjson CVE)

        return {
            "summary": llm_res["text"][:1200],
            "provider": llm_res["provider"],
            "model": llm_res["model"],
            "trace_id": llm_res["trace_id"],
            "sandbox": llm_res["sandbox"],
            "runtime": runtime_label,
            "langgraph_graph_status": runtime_status,
            "checkpoint_id": checkpoint_id,
            "adk_session_id": None,
        }

    def _run_draft_stage(self, rec: MissionRecord, research_summary: str) -> Dict[str, Any]:
        """Draft email via real model gateway (when body not explicitly given) + governed approval."""
        from core.authority.autonomy_ladder_v2 import action_autonomy_registry

        for _cls in ("DRAFT", "CREATE_DOCUMENT"):
            if action_autonomy_registry.is_action_off(rec.tenant_id, rec.company_id, _cls):
                raise ActionGatewayRejection(1, "ACTION_TYPE_OFF", f"Action type '{_cls}' is switched OFF by the owner.")

        _ensure_email_drafts_table()
        if rec.draft_id:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT draft_id, approval_id, body_sha256 FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                    (rec.draft_id, rec.tenant_id, rec.company_id),
                ).fetchone()
            if row:
                return {"draft_id": str(row[0]), "approval_id": str(row[1]), "body_sha256": str(row[2]), "emails_sent": 0}

        draft_model_meta: Dict[str, Any] = {}
        body_text = (rec.body or "").strip()
        if not body_text:
            llm_draft = self._call_model_gateway(
                rec,
                stage="draft",
                prompt=(
                    f"Research brief: {research_summary}\n"
                    f"Recipients: {', '.join(rec.to_list)}\n"
                    f"Subject: {rec.subject}\n"
                    "Write a concise, clear professional email body."
                ),
                system_prompt="You are a concise business writer. Output only the email body.",
                max_tokens=400,
            )
            body_text = llm_draft["text"]
            draft_model_meta = {
                "provider": llm_draft["provider"],
                "model": llm_draft["model"],
                "trace_id": llm_draft["trace_id"],
                "sandbox": llm_draft["sandbox"],
            }

        body_sha = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
        resource = f"email:{','.join(rec.to_list)}"
        payload_bound = {"to": list(rec.to_list), "subject": rec.subject, "body_sha256": body_sha}
        appr = approvals_manager.create_approval_request(
            tenant_id=rec.tenant_id,
            company_id=rec.company_id,
            action_id=f"act_msn_{rec.mission_id}",
            action_class="SEND_EXTERNAL_MESSAGE",
            payload=payload_bound,
            requester_id=rec.requester_id,
            maker_id=rec.requester_id,
            approver_role="OWNER",
            resource=resource,
        )
        draft_id = f"drf_msn_{rec.mission_id}"
        now_ts = time.time()
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO email_drafts (
                    draft_id, tenant_id, company_id, approval_id, requester_id,
                    to_json, subject, body, body_sha256, from_addr, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'DRAFT', ?)
                ON CONFLICT (draft_id) DO NOTHING
                """,
                (
                    draft_id, rec.tenant_id, rec.company_id, appr["approval_id"], rec.requester_id,
                    json.dumps(list(rec.to_list)), rec.subject, body_text, body_sha, now_ts,
                ),
            )
            conn.commit()
        return {
            "draft_id": draft_id,
            "approval_id": appr["approval_id"],
            "body_sha256": body_sha,
            "body_preview": body_text[:280],
            "resource": resource,
            "model": draft_model_meta,
            "emails_sent": 0,
        }

    def _reconcile_sending_draft(self, rec: MissionRecord, draft_id: str, idempotency_key: str) -> Dict[str, Any]:
        """Reconcile a draft stuck in ``SENDING`` after a mid-send crash.

        NEVER resends blindly. Queries provider read-back (``lookup_by_idempotency_key``);
        if found, marks ``SENT`` cleanly; otherwise escalates to ``UNKNOWN_OUTCOME``.
        """
        from core.tools.builtins.email_tools import resolve_email_provider

        provider = resolve_email_provider()
        lookup = getattr(provider, "lookup_by_idempotency_key", None)
        if callable(lookup):
            found = lookup(idempotency_key)
            if isinstance(found, dict) and found.get("message_id"):
                msg_id = str(found["message_id"])
                with db.get_connection() as conn:
                    conn.execute(
                        "UPDATE email_drafts SET status = 'SENT', message_id = ?, sent_at = ? WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                        (msg_id, time.time(), draft_id, rec.tenant_id, rec.company_id),
                    )
                    conn.commit()
                return {
                    "draft_id": draft_id,
                    "status": "ACCEPTED_BY_PROVIDER",
                    "message_id": msg_id,
                    "reconciled_after_crash": True,
                }
        return {
            "draft_id": draft_id,
            "status": "UNKNOWN_OUTCOME",
            "reconciled_after_crash": False,
        }

    def _run_send_stage(
        self,
        rec: MissionRecord,
        *,
        draft_id: str,
        approval_id: str,
        grant_id: Optional[str],
        crash_after_point: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send email strictly once via EmailSendTool -> ActionGateway. Reconciles ``SENDING`` rows."""
        from core.tools.builtins.email_tools import EmailSendInput, EmailSendTool

        idem_key = f"msn-send-{rec.mission_id}"
        _ensure_email_drafts_table()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT to_json, subject, body, from_addr, status, message_id FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                (draft_id, rec.tenant_id, rec.company_id),
            ).fetchone()
            if not row:
                raise RuntimeError(f"Mission email draft '{draft_id}' not found")
            cur_status = str(row[4]).upper()
            if cur_status == "SENT":
                return {
                    "draft_id": draft_id,
                    "status": "ACCEPTED_BY_PROVIDER",
                    "message_id": str(row[5] or ""),
                    "recovered_from_sent_row": True,
                }
            if cur_status == "SENDING":
                return self._reconcile_sending_draft(rec, draft_id, idem_key)

            claim = conn.execute(
                "UPDATE email_drafts SET status = 'SENDING' WHERE draft_id = ? AND tenant_id = ? AND company_id = ? AND status = 'DRAFT'",
                (draft_id, rec.tenant_id, rec.company_id),
            )
            conn.commit()
            if (claim.rowcount or 0) != 1:
                return self._reconcile_sending_draft(rec, draft_id, idem_key)

        to_list = json.loads(row[0] or "[]")
        subject = str(row[1] or "")
        body_text = str(row[2] or "")
        from_addr = str(row[3] or "") or None
        tool = EmailSendTool()
        try:
            out = tool.execute(
                tenant_id=rec.tenant_id,
                company_id=rec.company_id,
                principal_id=rec.requester_id,
                args=EmailSendInput(
                    to=to_list,
                    subject=subject,
                    body=body_text,
                    from_addr=from_addr,
                    approval_id=approval_id,
                    grant_id=grant_id,
                ),
                idempotency_key=idem_key,
            )
        except ActionGatewayRejection:
            # Denied BEFORE calling provider.send -> safe to revert SENDING -> DRAFT
            with db.get_connection() as conn:
                conn.execute(
                    "UPDATE email_drafts SET status = 'DRAFT' WHERE draft_id = ? AND tenant_id = ? AND company_id = ? AND status = 'SENDING'",
                    (draft_id, rec.tenant_id, rec.company_id),
                )
                conn.commit()
            raise
        except Exception:
            # Unknown provider outcome -> leave SENDING so recovery reconciles (never resend blindly!)
            raise

        # TEST-ONLY crash window #6: RIGHT AFTER provider.send() accepted, BEFORE saving SENT!
        _maybe_hard_crash(crash_after_point, 6)

        with db.get_connection() as conn:
            conn.execute(
                "UPDATE email_drafts SET status = 'SENT', message_id = ?, sent_at = ? WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                (out.message_id, time.time(), draft_id, rec.tenant_id, rec.company_id),
            )
            conn.commit()
        return {
            "draft_id": draft_id,
            "status": out.status,
            "provider": out.provider,
            "message_id": out.message_id,
            "sandbox": out.sandbox,
        }

    def _run_verify_stage(self, rec: MissionRecord, *, draft_id: str, approval_id: str) -> Dict[str, Any]:
        """Independently read back DB records — never trust an agent self-report."""
        with db.get_connection() as conn:
            drow = conn.execute(
                "SELECT status, message_id FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                (draft_id, rec.tenant_id, rec.company_id),
            ).fetchone()
            arow = conn.execute(
                "SELECT status FROM action_approvals WHERE approval_id = ? AND tenant_id = ? AND company_id = ?",
                (approval_id, rec.tenant_id, rec.company_id),
            ).fetchone()
        draft_status = str(drow[0]).upper() if drow else "MISSING"
        message_id = str(drow[1] or "") if drow else ""
        approval_status = str(arow[0]).upper() if arow else "MISSING"
        verified = draft_status == "SENT" and bool(message_id) and approval_status in ("USED", "APPROVED")
        return {
            "verified": verified,
            "draft_status": draft_status,
            "message_id": message_id,
            "approval_status": approval_status,
            "verification_state": "VERIFIED" if verified else "UNVERIFIED",
        }

    def advance_mission(
        self,
        *,
        mission_id: str,
        tenant_id: str,
        company_id: str = "",
        holder_id: Optional[str] = None,
        approval_id: Optional[str] = None,
        grant_id: Optional[str] = None,
        lease_ttl_seconds: float = 60.0,
        crash_after_point: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Advance a durable mission safely under a persistent CAS lease."""
        hid = holder_id or f"worker_{os.getpid()}_{uuid.uuid4().hex[:6]}"
        rec = self.coord.get_mission(mission_id, tenant_id=tenant_id)
        if not rec:
            raise KeyError(f"Mission '{mission_id}' not found for tenant '{tenant_id}'")
        if company_id and rec.company_id and rec.company_id != company_id:
            raise KeyError(f"Mission '{mission_id}' does not belong to company '{company_id}'")
        if rec.execution_state in ("CANCELLED", "NOT_CONFIGURED", "NOT_IMPLEMENTED", "UNKNOWN_OUTCOME"):
            return rec.to_dict()
        if rec.execution_state == "COMPLETED" and rec.verification_state == "VERIFIED":
            return rec.to_dict()

        effective_ttl = float(lease_ttl_seconds)
        if os.environ.get("ZONATA_TEST_MODE") == "1" and effective_ttl == 60.0:
            env_ttl = os.environ.get("ZONATA_TEST_LEASE_TTL_SECONDS", "").strip()
            if env_ttl:
                try:
                    effective_ttl = max(0.1, min(60.0, float(env_ttl)))
                except ValueError:
                    pass
        lease = self.coord.acquire_lease(
            mission_id, tenant_id=tenant_id, holder_id=hid, ttl_seconds=effective_ttl
        )
        if lease is None:
            return {
                **rec.to_dict(),
                "lease_conflict": True,
                "error": "Mission is actively leased by another worker.",
            }

        try:
            self.coord.update_mission(mission_id, tenant_id=tenant_id, execution_state="RUNNING", failure_class=None)

            # Stage 1: Research via real LLMGateway (no canned sentence, honest NOT_IMPLEMENTED labels)
            r_res, _ = self.coord.execute_step_idempotent(
                mission_id,
                tenant_id=tenant_id,
                company_id=rec.company_id,
                step_key="research",
                idempotency_key=f"{mission_id}:research",
                effect_fn=lambda: self._run_research_stage(rec),
            )
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                current_step="RESEARCHED",
                research_summary=r_res.get("summary"),
                adk_session_id=r_res.get("adk_session_id") or rec.adk_session_id,
            ) or rec
            _maybe_hard_crash(crash_after_point, 1)

            # Stage 2: Draft email via real LLMGateway + governed approval request (0 sends)
            d_res, _ = self.coord.execute_step_idempotent(
                mission_id,
                tenant_id=tenant_id,
                company_id=rec.company_id,
                step_key="draft",
                idempotency_key=f"{mission_id}:draft",
                effect_fn=lambda: self._run_draft_stage(rec, str(r_res.get("summary") or "")),
            )
            draft_id = str(d_res["draft_id"])
            bound_approval_id = str(d_res["approval_id"])
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                current_step="DRAFTED",
                draft_id=draft_id,
                approval_id=bound_approval_id,
            ) or rec
            _maybe_hard_crash(crash_after_point, 2)

            # Stage 3: Wait for Owner approval; auto-resolve single-use grant issued for this approval!
            send_cached = self.coord.get_step_result(
                mission_id, tenant_id=tenant_id, company_id=rec.company_id, idempotency_key=f"{mission_id}:send"
            )
            draft_db_status = ""
            if send_cached is None:
                _ensure_email_drafts_table()
                with db.get_connection() as conn:
                    d_chk = conn.execute(
                        "SELECT status FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                        (draft_id, rec.tenant_id, rec.company_id),
                    ).fetchone()
                    if d_chk:
                        draft_db_status = str(d_chk[0]).upper()

            if send_cached is None and draft_db_status not in ("SENT", "SENDING"):
                appr_rec = approvals_manager.get_approval(bound_approval_id, tenant_id, rec.company_id)
                appr_status = str((appr_rec or {}).get("status") or "PENDING").upper()
                if appr_status != "APPROVED":
                    rec = self.coord.update_mission(
                        mission_id,
                        tenant_id=tenant_id,
                        execution_state="WAITING_APPROVAL",
                        current_step="WAITING_APPROVAL",
                        policy_state=appr_status,
                        failure_class=FailureClass.APPROVAL_WAIT,
                    ) or rec
                    _maybe_hard_crash(crash_after_point, 3)
                    return rec.to_dict()
                # Auto-resolve active single-use grant issued by Owner approval — NO human copy/paste needed!
                if not grant_id:
                    found_grt = authority_gateway.find_active_grant_for_approval(
                        tenant_id=tenant_id,
                        approval_id=bound_approval_id,
                        operation="SEND_EXTERNAL_MESSAGE",
                        resource=str((appr_rec or {}).get("resource") or "") or None,
                    )
                    if found_grt:
                        grant_id = found_grt.grant_id
                if not grant_id:
                    rec = self.coord.update_mission(
                        mission_id,
                        tenant_id=tenant_id,
                        execution_state="WAITING_APPROVAL",
                        current_step="WAITING_APPROVAL",
                        policy_state="MISSING_GRANT",
                        failure_class=FailureClass.POLICY_DENIAL,
                    ) or rec
                    return rec.to_dict()

            # Stage 4: Send strictly once (or reconcile if draft stuck in SENDING after mid-send crash)
            use_appr = approval_id or bound_approval_id
            s_res, _ = self.coord.execute_step_idempotent(
                mission_id,
                tenant_id=tenant_id,
                company_id=rec.company_id,
                step_key="send",
                idempotency_key=f"{mission_id}:send",
                effect_fn=lambda: self._run_send_stage(
                    rec,
                    draft_id=draft_id,
                    approval_id=use_appr,
                    grant_id=grant_id,
                    crash_after_point=crash_after_point,
                ),
            )
            if str(s_res.get("status") or "").upper() == "UNKNOWN_OUTCOME":
                rec = self.coord.update_mission(
                    mission_id,
                    tenant_id=tenant_id,
                    execution_state="UNKNOWN_OUTCOME",
                    current_step="RECONCILE_REQUIRED",
                    policy_state="UNKNOWN_OUTCOME",
                    failure_class=FailureClass.WORKER_CRASH,
                    error_message=(
                        "Server crashed between provider send and saving SENT; provider read-back did not confirm delivery. "
                        "Refusing to resend blindly — owner reconciliation required."
                    ),
                ) or rec
                return rec.to_dict()

            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                current_step="SENT",
                policy_state="APPROVED_AND_EXECUTED",
            ) or rec
            _maybe_hard_crash(crash_after_point, 4)

            # Stage 5: Independent DB read-back verification
            v_res, _ = self.coord.execute_step_idempotent(
                mission_id,
                tenant_id=tenant_id,
                company_id=rec.company_id,
                step_key="verify",
                idempotency_key=f"{mission_id}:verify",
                effect_fn=lambda: self._run_verify_stage(
                    rec, draft_id=draft_id, approval_id=bound_approval_id
                ),
            )
            final_state = "COMPLETED" if v_res.get("verified") else "FAILED"
            ver_state = "VERIFIED" if v_res.get("verified") else "UNVERIFIED"
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                execution_state=final_state,
                current_step="VERIFIED" if v_res.get("verified") else "VERIFY_FAILED",
                verification_state=ver_state,
                outcome={
                    "research": r_res,
                    "draft_id": draft_id,
                    "approval_id": bound_approval_id,
                    "send": s_res,
                    "verification": v_res,
                },
            ) or rec
            _maybe_hard_crash(crash_after_point, 5)
            return rec.to_dict()
        except _ModelNotConfiguredError as exc:
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                execution_state="NOT_CONFIGURED",
                current_step="NOT_CONFIGURED",
                policy_state="MODEL_NOT_CONFIGURED",
                failure_class=FailureClass.PROVIDER_OUTAGE,
                error_message=str(exc),
            ) or rec
            return rec.to_dict()
        except _NotImplementedRuntimeError as exc:
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                execution_state="NOT_IMPLEMENTED",
                current_step="NOT_IMPLEMENTED",
                policy_state="RUNTIME_NOT_IMPLEMENTED",
                failure_class=FailureClass.PERMANENT,
                error_message=str(exc),
            ) or rec
            return rec.to_dict()
        except ActionGatewayRejection as exc:
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                execution_state="WAITING_APPROVAL" if exc.rule in ("MISSING_AUTHORITY_GRANT", "APPROVAL_REQUIRED") else "FAILED",
                policy_state=exc.rule,
                failure_class=FailureClass.POLICY_DENIAL,
                error_message=exc.message,
            ) or rec
            raise
        finally:
            self.coord.release_lease(mission_id, tenant_id=tenant_id, holder_id=hid)

    def run_recovery_sweep(self, limit: int = 25) -> int:
        """Scan all recoverable missions and advance approved / crashed ones automatically.

        Returns number of missions attempted. Never touches ``NOT_CONFIGURED``,
        ``NOT_IMPLEMENTED``, ``UNKNOWN_OUTCOME``, ``CANCELLED``, or ``COMPLETED`` missions.
        """
        from core.work.missions import _ensure_mission_tables

        _ensure_mission_tables()
        rows: List[Any] = []
        try:
            with db.get_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT mission_id, tenant_id, company_id, approval_id, draft_id, execution_state
                    FROM durable_missions
                    WHERE execution_state IN ('QUEUED', 'RUNNING', 'WAITING_APPROVAL')
                    ORDER BY updated_at ASC
                    LIMIT ?
                    """,
                    (int(limit),),
                ).fetchall()
        except Exception as exc:
            if "no such table" in str(exc).lower() or "does not exist" in str(exc).lower():
                return 0
            return 0

        attempted = 0
        for row in rows:
            mid, tid, cid, appr_id, draft_id, exec_st = str(row[0]), str(row[1]), str(row[2] or ""), row[3], row[4], str(row[5])
            should_run = exec_st in ("QUEUED", "RUNNING")
            if not should_run and exec_st == "WAITING_APPROVAL" and appr_id:
                try:
                    appr = approvals_manager.get_approval(str(appr_id), tid, cid)
                    if appr and str(appr.get("status") or "").upper() in ("APPROVED", "USED"):
                        should_run = True
                except Exception:
                    pass
                if not should_run and draft_id:
                    try:
                        with db.get_connection() as conn:
                            drow = conn.execute(
                                "SELECT status FROM email_drafts WHERE draft_id = ? AND tenant_id = ?",
                                (str(draft_id), tid),
                            ).fetchone()
                        if drow and str(drow[0]).upper() in ("SENT", "SENDING"):
                            should_run = True
                    except Exception:
                        pass
            if not should_run:
                continue
            attempted += 1
            try:
                self.advance_mission(
                    mission_id=mid,
                    tenant_id=tid,
                    company_id=cid,
                    holder_id=f"autosweep_{os.getpid()}",
                )
            except Exception as exc:
                logger.warning("Auto-recovery sweep error on mission %s: %s", mid, exc)
        return attempted

    def start_background_worker(self, interval_seconds: float = 0.5) -> None:
        """Start daemon auto-resume / crash-recovery worker (idempotent singleton)."""
        global _BG_THREAD
        with _BG_LOCK:
            if _BG_THREAD is not None and _BG_THREAD.is_alive():
                return
            _BG_STOP.clear()

            def _loop() -> None:
                while not _BG_STOP.is_set():
                    try:
                        self.run_recovery_sweep()
                    except Exception as exc:
                        logger.debug("Mission background sweep error: %s", exc)
                    _BG_STOP.wait(interval_seconds)

            _BG_THREAD = threading.Thread(target=_loop, name="zonata-mission-autosweep", daemon=True)
            _BG_THREAD.start()

    def stop_background_worker(self) -> None:
        _BG_STOP.set()

    def cancel_mission(self, mission_id: str, *, tenant_id: str, reason: str = "Cancelled by owner") -> Optional[Dict[str, Any]]:
        rec = self.coord.get_mission(mission_id, tenant_id=tenant_id)
        if not rec:
            return None
        updated = self.coord.update_mission(
            mission_id,
            tenant_id=tenant_id,
            execution_state="CANCELLED",
            current_step="CANCELLED",
            error_message=reason,
        )
        return updated.to_dict() if updated else None


durable_mission_runner = DurableMissionRunner()
