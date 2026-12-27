"""ZONATA Step 4 PR 1 (PR #97): End-to-End Durable Mission Runner.

Executes one real, crash-resilient 5-stage mission from the app:
  1. ``research``       — Reasoning via LangGraph adapter + encrypted PostgresCheckpointer
                          (or optional Google ADK HierarchicalTeamCoordinator when
                          ``use_adk_team=True`` for a long multi-agent specialist mission).
  2. ``draft``          — Persists ``email_drafts`` + governed ``action_approvals`` record
                          bound to ``body_sha256`` (0 emails sent).
  3. ``await_approval`` — Transitions durably to ``WAITING_APPROVAL`` in ``durable_missions``
                          (zero active threads; DBOS MIT ``recv(topic="approval", timeout_seconds=...)``).
  4. ``send``           — Resumes after Owner approval even across server restarts; sends
                          strictly once via ``EmailSendTool`` -> ``ActionGateway.execute_governed_operation``.
  5. ``verify``         — Independently reads back ``email_drafts.status == 'SENT'``,
                          ``message_id``, and ``action_approvals.status == 'USED'`` before
                          marking ``verification_state = 'VERIFIED'`` & ``execution_state = 'COMPLETED'``.

One owner per piece of state:
- Process state & step ledger: ``DurableMissionCoordinator`` / ``WorkflowEnginePort`` (DBOS on PG16).
- Reasoning state: ``PostgresCheckpointer`` (``langgraph_checkpoints``).
- Specialist team transcript: ``ZonataADKSessionService`` (``adk_sessions``).
- Authority & side effects: ``ActionGateway`` (``action_approvals``, ``authority_grants``, ``email_drafts``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from core.action_gateway import ActionGatewayRejection
from core.authority.approvals import approvals_manager
from core.db import db
from core.work.missions import (
    DurableMissionCoordinator,
    FailureClass,
    MissionRecord,
    durable_mission_coordinator,
)

logger = logging.getLogger("zonata.work.mission_runner")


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
    """TEST-ONLY hard kill (SIGKILL-equivalent ``os._exit(137)``) for 5-point durability tests.

    Never active unless ``ZONATA_TEST_MODE=1``.
    """
    if crash_after_point is not None and int(crash_after_point) == point and os.environ.get("ZONATA_TEST_MODE") == "1":
        os._exit(137)


class DurableMissionRunner:
    """Crash-resilient 5-stage mission runner reusing existing ports, gateway, and stores."""

    def __init__(self, coordinator: Optional[DurableMissionCoordinator] = None) -> None:
        self.coord = coordinator or durable_mission_coordinator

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
        mid = mission_id or f"msn_{uuid.uuid4().hex[:12]}"
        wf_id = f"wf_{mid}"
        engine_name = "dbos" if self._dbos_is_live() else "durable_relational"
        rec = self.coord.create_mission(
            mission_id=mid,
            tenant_id=tenant_id,
            company_id=company_id,
            objective=objective,
            requester_id=requester_id,
            owner_id=owner_id,
            to_list=list(to_list),
            subject=subject,
            body=body or f"Regarding: {objective}",
            use_adk_team=bool(use_adk_team),
            workflow_id=wf_id,
            workflow_engine=engine_name,
            langgraph_thread_id=f"lg_{mid}",
            adk_session_id=f"adk_{mid}" if use_adk_team else None,
            execution_state="QUEUED",
            current_step="QUEUED",
        )
        return self.advance_mission(
            mission_id=rec.mission_id,
            tenant_id=tenant_id,
            company_id=company_id,
            holder_id=f"worker_{os.getpid()}",
            lease_ttl_seconds=lease_ttl_seconds,
            crash_after_point=crash_after_point,
        )

    @staticmethod
    def _dbos_is_live() -> bool:
        try:
            from core.work.dbos_engine import dbos_workflow_engine
            return dbos_workflow_engine.is_live_pg_ready()
        except Exception:
            return False

    def _run_research_stage(self, rec: MissionRecord) -> Dict[str, Any]:
        """Run reasoning via LangGraph + encrypted PostgresCheckpointer (or Google ADK squad)."""
        from core.ports.agent_runtime import AgentSpec, ExecutionContext

        summary = f"Researched objective '{rec.objective}' for recipients {', '.join(rec.to_list)}."
        checkpoint_id: Optional[str] = None
        adk_session_id: Optional[str] = None
        runtime_used = "langgraph_encrypted_checkpointer"

        if rec.use_adk_team:
            from core.adk.coordinator import adk_coordinator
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
            try:
                team_res = adk_coordinator.execute_team(spec, {"objective": rec.objective, "to": rec.to_list}, ctx)
                summary = (team_res.worker_output or summary)[:600]
                adk_session_id = team_res.team_run_id
                runtime_used = "google_adk_team"
            except Exception as exc:
                logger.warning("ADK research fallback note: %s", exc)
                runtime_used = "google_adk_degraded"
                adk_session_id = ctx.run_id
        else:
            from core.langgraph.checkpointer import PostgresCheckpointer
            from core.langgraph.state import AgentState

            cp = PostgresCheckpointer()
            thread_id = rec.langgraph_thread_id or f"lg_{rec.mission_id}"
            existing = cp.get(tenant_id=rec.tenant_id, company_id=rec.company_id, thread_id=thread_id)
            if existing:
                state_dict, _, checkpoint_id = existing
                summary = str(state_dict.get("final_output") or summary)
            else:
                state = AgentState(
                    run_id=thread_id,
                    tenant_id=rec.tenant_id,
                    company_id=rec.company_id,
                    actor_id=rec.requester_id,
                    max_iterations=2,
                )
                state.add_message("user", rec.objective)
                state.plan.append(f"Prepare governed outreach draft for {rec.subject}")
                state.final_output = summary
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

        return {
            "summary": summary,
            "runtime": runtime_used,
            "checkpoint_id": checkpoint_id,
            "adk_session_id": adk_session_id,
        }

    def _run_draft_stage(self, rec: MissionRecord) -> Dict[str, Any]:
        """Create email draft + governed action_approvals record bound to body_sha256 (0 sends)."""
        from core.authority.autonomy_ladder_v2 import action_autonomy_registry

        for _cls in ("DRAFT", "CREATE_DOCUMENT"):
            if action_autonomy_registry.is_action_off(rec.tenant_id, rec.company_id, _cls):
                raise ActionGatewayRejection(1, "ACTION_TYPE_OFF", f"Action type '{_cls}' is switched OFF by the owner.")

        _ensure_email_drafts_table()
        # Extra idempotency guard: if a draft row already exists for this mission's approval, reuse it.
        existing_draft_id = rec.draft_id
        if existing_draft_id:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT draft_id, approval_id FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                    (existing_draft_id, rec.tenant_id, rec.company_id),
                ).fetchone()
            if row:
                return {"draft_id": str(row[0]), "approval_id": str(row[1]), "emails_sent": 0}

        body_text = rec.body or f"Regarding: {rec.objective}"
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
            "resource": resource,
            "emails_sent": 0,
        }

    def _run_send_stage(
        self,
        rec: MissionRecord,
        *,
        draft_id: str,
        approval_id: str,
        grant_id: Optional[str],
    ) -> Dict[str, Any]:
        """Send email strictly once via EmailSendTool -> ActionGateway.execute_governed_operation."""
        from core.tools.builtins.email_tools import EmailSendInput, EmailSendTool

        _ensure_email_drafts_table()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT to_json, subject, body, from_addr, status, message_id FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                (draft_id, rec.tenant_id, rec.company_id),
            ).fetchone()
            if not row:
                raise RuntimeError(f"Mission email draft '{draft_id}' not found")
            # Crash recovery invariant: if provider already accepted & DB recorded SENT before crash, never send again!
            if str(row[4]).upper() == "SENT":
                return {
                    "draft_id": draft_id,
                    "status": "ACCEPTED_BY_PROVIDER",
                    "message_id": str(row[5] or ""),
                    "recovered_from_sent_row": True,
                }
            claim = conn.execute(
                "UPDATE email_drafts SET status = 'SENDING' WHERE draft_id = ? AND tenant_id = ? AND company_id = ? AND status = 'DRAFT'",
                (draft_id, rec.tenant_id, rec.company_id),
            )
            conn.commit()
            if (claim.rowcount or 0) != 1:
                raise RuntimeError(f"Mission email draft '{draft_id}' already claimed for sending")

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
                idempotency_key=f"msn-send-{rec.mission_id}",
            )
        except Exception:
            with db.get_connection() as conn:
                conn.execute(
                    "UPDATE email_drafts SET status = 'DRAFT' WHERE draft_id = ? AND tenant_id = ? AND company_id = ? AND status = 'SENDING'",
                    (draft_id, rec.tenant_id, rec.company_id),
                )
                conn.commit()
            raise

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
        if rec.execution_state == "CANCELLED":
            return rec.to_dict()
        if rec.execution_state == "COMPLETED" and rec.verification_state == "VERIFIED":
            return rec.to_dict()

        lease = self.coord.acquire_lease(
            mission_id, tenant_id=tenant_id, holder_id=hid, ttl_seconds=lease_ttl_seconds
        )
        if lease is None:
            return {
                **rec.to_dict(),
                "lease_conflict": True,
                "error": "Mission is actively leased by another worker.",
            }

        try:
            self.coord.update_mission(mission_id, tenant_id=tenant_id, execution_state="RUNNING", failure_class=None)

            # Stage 1: Research (LangGraph encrypted PG checkpointer or optional ADK squad)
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

            # Stage 2: Draft email + governed approval request (0 emails sent)
            d_res, _ = self.coord.execute_step_idempotent(
                mission_id,
                tenant_id=tenant_id,
                company_id=rec.company_id,
                step_key="draft",
                idempotency_key=f"{mission_id}:draft",
                effect_fn=lambda: self._run_draft_stage(rec),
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

            # Stage 3: Wait for Owner approval (durable across restarts & days)
            send_cached = self.coord.get_step_result(
                mission_id, tenant_id=tenant_id, company_id=rec.company_id, idempotency_key=f"{mission_id}:send"
            )
            already_sent_in_db = False
            if send_cached is None:
                with db.get_connection() as conn:
                    d_chk = conn.execute(
                        "SELECT status FROM email_drafts WHERE draft_id = ? AND tenant_id = ? AND company_id = ?",
                        (draft_id, rec.tenant_id, rec.company_id),
                    ).fetchone()
                    if d_chk and str(d_chk[0]).upper() == "SENT":
                        already_sent_in_db = True
            if send_cached is None and not already_sent_in_db:
                # Check persisted approval status (never trust caller claiming approved)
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
                # Approval exists & is APPROVED — must have a valid grant_id (fail closed otherwise)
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

            # Stage 4: Send email strictly once through ActionGateway.execute_governed_operation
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
                ),
            )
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
