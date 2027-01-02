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
from core.db import db, tenant_scope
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
            "input_tokens": int(getattr(res, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(res, "output_tokens", 0) or 0),
            "cost_micro_usd": int(getattr(res, "cost_micro_usd", 0) or 0),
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
        budget_minor: int = 0,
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
        safe_budget_minor = max(0, int(budget_minor or 0))

        rec = self.coord.create_mission(
            mission_id=mid,
            tenant_id=tenant_id,
            company_id=company_id,
            objective=objective,
            requester_id=requester_id,
            owner_id=owner_id,
            budget_minor=safe_budget_minor,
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

        # Enforce per-mission LLM budget ceiling via authoritative llm_budget_manager (1 minor = 1 cent = 10,000 micro-USD)
        if safe_budget_minor > 0:
            from core.llm.budget import llm_budget_manager
            llm_budget_manager.set_budget(
                tenant_id=tenant_id,
                company_id=company_id,
                entity_type="MISSION",
                entity_id=mid,
                allocated_micro_usd=safe_budget_minor * 10_000,
                caller_principal_type="OWNER",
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

        # Otherwise advance in-process (e.g. test-mode SQLite durable runner or crash-injection test).
        # If autosweep grabbed the brand-new QUEUED row milliseconds before us, wait briefly
        # so the caller sees WAITING_APPROVAL (or terminal state) rather than stale QUEUED.
        res = self.advance_mission(
            mission_id=rec.mission_id,
            tenant_id=tenant_id,
            company_id=company_id,
            holder_id=f"worker_{os.getpid()}",
            lease_ttl_seconds=lease_ttl_seconds,
            crash_after_point=crash_after_point,
        )
        if res.get("lease_conflict") and crash_after_point is None:
            deadline = time.time() + 10.0
            while time.time() < deadline:
                cur = self.coord.get_mission(mid, tenant_id=tenant_id)
                if cur and cur.execution_state in (
                    "WAITING_APPROVAL", "COMPLETED", "FAILED", "NOT_CONFIGURED", "NOT_IMPLEMENTED", "UNKNOWN_OUTCOME", "CANCELLED"
                ):
                    return cur.to_dict()
                time.sleep(0.1)
            cur = self.coord.get_mission(mid, tenant_id=tenant_id)
            return cur.to_dict() if cur else res
        return res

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
            "input_tokens": int(llm_res.get("input_tokens") or 0),
            "output_tokens": int(llm_res.get("output_tokens") or 0),
            "cost_micro_usd": int(llm_res.get("cost_micro_usd") or 0),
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
                "input_tokens": int(llm_draft.get("input_tokens") or 0),
                "output_tokens": int(llm_draft.get("output_tokens") or 0),
                "cost_micro_usd": int(llm_draft.get("cost_micro_usd") or 0),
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

    def _try_reissue_short_lived_grant(
        self,
        rec: MissionRecord,
        appr_rec: Dict[str, Any],
        draft_id: str,
    ) -> Tuple[Optional[str], str, bool, str]:
        """Safely reissue a fresh short-lived single-use grant after an outage longer than grant TTL.

        Returns ``(grant_id, denial_code, is_permanent, detail)``.
        Refuses to reissue unless ALL invariants hold:
        1. Approval is in ``(rec.tenant_id, rec.company_id)``, status == ``APPROVED``,
           unexpired (``expires_at > now``), and unused (``used_at is None``).
        2. Recorded approver is a non-self, non-governed (human) principal.
        3. No prior grant for this approval was explicitly revoked or already consumed.
        4. Stored draft is still ``DRAFT``, bound to this approval, and recomputed
           SHA-256 + ``compute_payload_digest`` + ``resource`` exactly match the approval.
        5. Owner ``Off`` switch for ``SEND_EXTERNAL_MESSAGE`` is clear.
        6. All kill switches (platform/global, tenant, company, agent, employee, mission,
           integration, external communication, tool, coordination) are clear.
        """
        from core.action_envelope import ActionEnvelope
        from core.action_gateway import action_gateway
        from core.authority.approvals import compute_payload_digest
        from core.authority.autonomy_ladder_v2 import action_autonomy_registry
        from core.authority.types import GOVERNED_PRINCIPAL_TYPES
        from core.evidence_service import evidence_service

        now = time.time()
        bound_approval_id = str(appr_rec.get("approval_id") or "")
        if (
            not bound_approval_id
            or str(appr_rec.get("tenant_id") or "") != rec.tenant_id
            or str(appr_rec.get("company_id") or "") != rec.company_id
        ):
            return None, "APPROVAL_SCOPE_MISMATCH", True, "Approval does not belong to mission tenant/company."

        if str(appr_rec.get("status") or "").upper() != "APPROVED":
            return None, f"APPROVAL_{str(appr_rec.get('status') or 'INVALID').upper()}", True, "Approval is not in APPROVED state."

        if appr_rec.get("used_at") is not None or str(appr_rec.get("used_by_action_id") or "").strip():
            return None, "APPROVAL_ALREADY_USED", True, "Approval has already been consumed."

        expires_at = appr_rec.get("expires_at")
        if expires_at is None or float(expires_at) <= now:
            return None, "APPROVAL_EXPIRED", True, "Approval itself has expired; fresh owner approval is required."

        approver_id = str(appr_rec.get("approver_id") or "").strip()
        approver_type = str(appr_rec.get("approver_type") or "").strip()
        requester_id = str(appr_rec.get("requester_id") or rec.requester_id).strip()
        governed = {p.value for p in GOVERNED_PRINCIPAL_TYPES}
        if not approver_id or not approver_type or approver_type in governed or approver_id == requester_id:
            return None, "APPROVAL_INVALID_APPROVER", True, "Approval lacks a valid non-self human approver."

        operation = str(appr_rec.get("action_class") or "SEND_EXTERNAL_MESSAGE")
        resource = str(appr_rec.get("resource") or "")
        if operation != "SEND_EXTERNAL_MESSAGE" or not resource:
            return None, "APPROVAL_SCOPE_MISMATCH", True, "Approval operation/resource does not match mission send."

        # Verify no revoked or consumed grant exists for this approval
        g_state = authority_gateway.inspect_grants_for_approval(
            tenant_id=rec.tenant_id,
            approval_id=bound_approval_id,
            operation=operation,
            resource=resource,
            now=now,
        )
        if g_state["active_grant"] is not None:
            return g_state["active_grant"].grant_id, "GRANT_ACTIVE", False, ""
        if g_state["has_revoked"]:
            return None, "APPROVAL_REVOKED_GRANT", True, "A grant linked to this approval was explicitly revoked; refusing to reissue."
        if g_state["has_used"]:
            return None, "GRANT_ALREADY_USED", True, "A grant linked to this approval was already consumed; refusing to reissue."

        # Verify stored draft payload matches the approved SHA-256 digest & resource
        _ensure_email_drafts_table()
        with db.get_connection() as conn:
            drow = conn.execute(
                """
                SELECT status, approval_id, to_json, subject, body, body_sha256
                FROM email_drafts
                WHERE draft_id = ? AND tenant_id = ? AND company_id = ?
                """,
                (draft_id, rec.tenant_id, rec.company_id),
            ).fetchone()
        if not drow:
            return None, "PAYLOAD_TAMPERED", True, "Bound email draft is missing."
        d_status, d_appr, d_to_json, d_subject, d_body, d_body_sha = (
            str(drow[0] or "").upper(),
            str(drow[1] or ""),
            str(drow[2] or "[]"),
            str(drow[3] or ""),
            str(drow[4] or ""),
            str(drow[5] or ""),
        )
        if d_status != "DRAFT" or d_appr != bound_approval_id:
            return None, "PAYLOAD_TAMPERED", True, f"Draft status '{d_status}' or approval binding mismatch."
        try:
            actual_to = json.loads(d_to_json)
            if not isinstance(actual_to, list):
                raise ValueError("to_json must be a list")
        except Exception:
            return None, "PAYLOAD_TAMPERED", True, "Draft recipient list is malformed."
        actual_body_sha = hashlib.sha256(d_body.encode("utf-8")).hexdigest()
        actual_resource = f"email:{','.join(actual_to)}"
        actual_digest = compute_payload_digest({"to": actual_to, "subject": d_subject, "body_sha256": actual_body_sha})
        expected_digest = str(appr_rec.get("payload_digest") or "")
        if (
            actual_body_sha != d_body_sha
            or actual_resource != resource
            or not expected_digest
            or actual_digest != expected_digest
        ):
            return None, "PAYLOAD_TAMPERED", True, "Draft payload digest or resource changed after approval; refusing to reissue grant."

        # Check Owner 'Off' permission switch (transient — owner may re-enable)
        if action_autonomy_registry.is_action_off(rec.tenant_id, rec.company_id, "SEND_EXTERNAL_MESSAGE"):
            return None, "ACTION_TYPE_OFF", False, "Action type 'SEND_EXTERNAL_MESSAGE' is switched OFF by the owner."

        # Check ALL kill switches (transient — owner may release)
        env = ActionEnvelope.create(
            tenant_id=rec.tenant_id,
            company_id=rec.company_id,
            agent_id=requester_id,
            capability_id="email.send",
            target=resource,
            intent=f"reissue_grant:{rec.mission_id}",
            parameters={"mission_id": rec.mission_id, "integration_id": "email"},
            action_class="SEND_EXTERNAL_MESSAGE",
            mission_id=rec.mission_id,
            approval_id=bound_approval_id,
            principal_id=requester_id,
        )
        ks_hit = action_gateway._check_kill_switches(env)
        if ks_hit is not None:
            return None, ks_hit[0], False, ks_hit[1]

        # All invariants passed — issue a fresh short-lived (300s) single-use grant!
        fresh = authority_gateway.issue_grant(
            tenant_id=rec.tenant_id,
            identity_id=requester_id,
            operation=operation,
            resource=resource,
            granted_by=approver_id,
            granted_by_type=approver_type,
            ttl_seconds=300.0,
            single_use=True,
            metadata={
                "approval_id": bound_approval_id,
                "mission_id": rec.mission_id,
                "reissued_after_expiry": True,
                "previous_expired_grant_ids": list(g_state["expired_grant_ids"]),
            },
        )
        try:
            evidence_service.record_event(
                tenant_id=rec.tenant_id,
                company_id=rec.company_id,
                event_type="GRANT_REISSUED_AFTER_EXPIRY",
                payload={
                    "mission_id": rec.mission_id,
                    "approval_id": bound_approval_id,
                    "grant_id": fresh.grant_id,
                    "previous_expired_grant_ids": list(g_state["expired_grant_ids"]),
                    "payload_digest": actual_digest,
                },
                agent_id=requester_id,
                action_id=f"act_msn_{rec.mission_id}",
                verification_state="VERIFIED",
            )
        except Exception:
            pass
        return fresh.grant_id, "GRANT_REISSUED", False, ""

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
        verified = draft_status == "SENT" and bool(message_id) and approval_status == "USED"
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
                # If a workflow replay (e.g. DBOS.recv()) passed a grant_id that has
                # since EXPIRED during an outage, clear ONLY GRANT_EXPIRED so it flows
                # through the strict _try_reissue_short_lived_grant() invariants below.
                # Revoked/used/cross-tenant/non-transferable grants are NEVER cleared!
                if grant_id:
                    _g_ok, _g_code = authority_gateway.verify_grant(
                        grant_id,
                        tenant_id=tenant_id,
                        identity_id=str((appr_rec or {}).get("requester_id") or rec.requester_id),
                        operation="SEND_EXTERNAL_MESSAGE",
                        resource=str((appr_rec or {}).get("resource") or ""),
                    )
                    if not _g_ok and _g_code == "GRANT_EXPIRED":
                        grant_id = None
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
                # If outage outlasted the short-lived grant TTL, safely reissue ONLY if approval
                # is still valid, unused, unrevoked, payload unchanged, kill switch & Off clear.
                if not grant_id:
                    re_grant_id, re_code, re_perm, re_detail = self._try_reissue_short_lived_grant(
                        rec, appr_rec or {}, draft_id
                    )
                    if re_grant_id:
                        grant_id = re_grant_id
                    else:
                        next_state = "FAILED" if re_perm else "WAITING_APPROVAL"
                        rec = self.coord.update_mission(
                            mission_id,
                            tenant_id=tenant_id,
                            execution_state=next_state,
                            current_step="DENIED" if re_perm else "WAITING_APPROVAL",
                            policy_state=re_code,
                            failure_class=FailureClass.POLICY_DENIAL,
                            error_message=re_detail or None,
                        ) or rec
                        return rec.to_dict()

            # Stage 4: Send strictly once (never allow caller-supplied approval_id to swap bound_approval_id!)
            if approval_id and str(approval_id) != bound_approval_id:
                rec = self.coord.update_mission(
                    mission_id,
                    tenant_id=tenant_id,
                    execution_state="FAILED",
                    current_step="DENIED",
                    policy_state="APPROVAL_ID_MISMATCH",
                    failure_class=FailureClass.POLICY_DENIAL,
                    error_message="Caller-supplied approval_id does not match the mission's bound approval_id.",
                ) or rec
                return rec.to_dict()
            use_appr = bound_approval_id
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
                reclaim_stale_running=True,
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
            llm_calls: List[Dict[str, Any]] = []
            if r_res.get("provider"):
                llm_calls.append({
                    "stage": "research",
                    "provider": r_res.get("provider"),
                    "model": r_res.get("model"),
                    "input_tokens": int(r_res.get("input_tokens") or 0),
                    "output_tokens": int(r_res.get("output_tokens") or 0),
                    "cost_micro_usd": int(r_res.get("cost_micro_usd") or 0),
                    "trace_id": r_res.get("trace_id"),
                    "sandbox": bool(r_res.get("sandbox", False)),
                })
            _d_mod = d_res.get("model") if isinstance(d_res.get("model"), dict) else {}
            if _d_mod.get("provider"):
                llm_calls.append({
                    "stage": "draft",
                    "provider": _d_mod.get("provider"),
                    "model": _d_mod.get("model"),
                    "input_tokens": int(_d_mod.get("input_tokens") or 0),
                    "output_tokens": int(_d_mod.get("output_tokens") or 0),
                    "cost_micro_usd": int(_d_mod.get("cost_micro_usd") or 0),
                    "trace_id": _d_mod.get("trace_id"),
                    "sandbox": bool(_d_mod.get("sandbox", False)),
                })
            llm_usage = {
                "calls": llm_calls,
                "total_input_tokens": sum(c["input_tokens"] for c in llm_calls),
                "total_output_tokens": sum(c["output_tokens"] for c in llm_calls),
                "total_cost_micro_usd": sum(c["cost_micro_usd"] for c in llm_calls),
                "budget_minor": int(rec.budget_minor or 0),
                "sandbox": any(c["sandbox"] for c in llm_calls),
            }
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
                    "llm_usage": llm_usage,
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
            _transient_hold_rules = (
                "MISSING_AUTHORITY_GRANT",
                "APPROVAL_REQUIRED",
                "KILL_SWITCH_ACTIVE",
                "KILLSWITCH_TRIGGERED",
                "ACTION_TYPE_OFF",
            )
            rec = self.coord.update_mission(
                mission_id,
                tenant_id=tenant_id,
                execution_state="WAITING_APPROVAL" if exc.rule in _transient_hold_rules else "FAILED",
                policy_state=exc.rule,
                failure_class=FailureClass.POLICY_DENIAL,
                error_message=exc.message,
            ) or rec
            raise
        except Exception as exc:
            _ename = type(exc).__name__
            if _ename == "BudgetExhaustionError":
                rec = self.coord.update_mission(
                    mission_id,
                    tenant_id=tenant_id,
                    execution_state="FAILED",
                    current_step="BUDGET_EXCEEDED",
                    policy_state="MISSION_BUDGET_EXCEEDED",
                    failure_class=FailureClass.POLICY_DENIAL,
                    error_message=str(exc),
                ) or rec
                return rec.to_dict()
            if _ename == "DataPolicyViolationError":
                _pcode = "FREE_ONLY_POLICY_BLOCKED" if "FREE_ONLY_POLICY_BLOCKED" in str(exc) else "DATA_CLASS_POLICY_BLOCKED"
                rec = self.coord.update_mission(
                    mission_id,
                    tenant_id=tenant_id,
                    execution_state="FAILED",
                    current_step="POLICY_BLOCKED",
                    policy_state=_pcode,
                    failure_class=FailureClass.POLICY_DENIAL,
                    error_message=str(exc),
                ) or rec
                return rec.to_dict()
            raise
        finally:
            self.coord.release_lease(mission_id, tenant_id=tenant_id, holder_id=hid)

    def run_recovery_sweep(self, limit: int = 25) -> int:
        """Scan prioritized recoverable missions and advance them without starvation.

        Uses SQL-level prioritized buckets so hundreds of unapproved ``WAITING_APPROVAL``
        missions (or paused kill-switched missions) can NEVER starve a newly approved
        mission or a crashed ``RUNNING`` one:
        1. ``WAITING_APPROVAL`` joined directly to ``APPROVED``/``USED`` approvals
           (ready missions strictly ahead of ``KILL_SWITCH_ACTIVE``/``ACTION_TYPE_OFF``
           paused missions, which back off 5s; FIFO by ``updated_at``).
        2. ``QUEUED`` / ``RUNNING`` missions (FIFO by ``updated_at``).
        3. ``WAITING_APPROVAL`` joined to ``SENDING`` / ``SENT`` drafts (mid-send recovery).

        Every bucket skips actively leased missions and scopes all JOINs by ``tenant_id``.
        Never touches ``NOT_CONFIGURED``, ``NOT_IMPLEMENTED``, ``UNKNOWN_OUTCOME``,
        ``CANCELLED``, ``FAILED``, or ``COMPLETED`` missions.
        """
        from core.work.missions import _ensure_mission_tables

        _ensure_mission_tables()
        now = time.time()
        lim = max(1, int(limit))
        seen: set = set()
        candidates: List[Tuple[str, str, str]] = []

        def _collect_scoped(tid: Optional[str], sql: str, params: Tuple[Any, ...]) -> List[Tuple[str, str, str]]:
            out: List[Tuple[str, str, str]] = []
            try:
                if tid:
                    with tenant_scope(tid, ""):
                        with db.get_connection() as conn:
                            rows = conn.execute(sql, params).fetchall()
                else:
                    with db.get_connection() as conn:
                        rows = conn.execute(sql, params).fetchall()
                for row in rows:
                    out.append((str(row[0]), str(row[1]), str(row[2] or "")))
            except Exception as exc:
                msg = str(exc).lower()
                if "no such table" in msg or "does not exist" in msg:
                    return out
                logger.warning("Recovery sweep bucket query failed: %s", exc)
            return out

        def _append_unique(items: List[Tuple[str, str, str]]) -> None:
            for mid, tid, cid in items:
                if mid not in seen:
                    seen.add(mid)
                    candidates.append((mid, tid, cid))

        def _collect_bucket(sql: str, params: Tuple[Any, ...]) -> None:
            # On PostgreSQL with forced RLS, enumerate tenants first and query under tenant_scope
            # so a non-superuser role sweeps every tenant fairly without being blocked by RLS.
            if db.is_postgresql():
                tenant_ids: List[str] = []
                try:
                    with db.get_connection() as conn:
                        tenant_ids = [str(r[0]) for r in conn.execute("SELECT tenant_id FROM tenants ORDER BY tenant_id").fetchall() if r[0]]
                except Exception:
                    tenant_ids = []
                if tenant_ids:
                    per_tenant: List[List[Tuple[str, str, str]]] = []
                    for _tid in tenant_ids:
                        rows = _collect_scoped(_tid, sql, params)
                        if rows:
                            per_tenant.append(rows)
                    # Round-robin interleave across tenants so no single tenant can starve another.
                    max_len = max((len(lst) for lst in per_tenant), default=0)
                    for idx in range(max_len):
                        for lst in per_tenant:
                            if idx < len(lst):
                                _append_unique([lst[idx]])
                            if len(candidates) >= lim:
                                return
                    return
            _append_unique(_collect_scoped(None, sql, params))

        # Bucket 1: Approved missions waiting to resume (never starved by unapproved backlog
        # OR by another tenant's kill-switch/approved storm!). Ready missions sort ahead of
        # paused missions, tenant_rank guarantees strict cross-tenant round-robin fairness,
        # and paused missions back off 5s between re-checks.
        _collect_bucket(
            """
            SELECT mission_id, tenant_id, company_id
            FROM (
                SELECT m.mission_id,
                       m.tenant_id,
                       m.company_id,
                       m.updated_at,
                       CASE WHEN COALESCE(m.policy_state, '') IN ('KILL_SWITCH_ACTIVE', 'ACTION_TYPE_OFF') THEN 1 ELSE 0 END AS is_paused,
                       ROW_NUMBER() OVER (
                           PARTITION BY m.tenant_id,
                                        CASE WHEN COALESCE(m.policy_state, '') IN ('KILL_SWITCH_ACTIVE', 'ACTION_TYPE_OFF') THEN 1 ELSE 0 END
                           ORDER BY m.updated_at ASC
                       ) AS tenant_rank
                FROM durable_missions m
                INNER JOIN action_approvals a
                    ON a.approval_id = m.approval_id AND a.tenant_id = m.tenant_id
                LEFT JOIN durable_mission_leases l
                    ON l.mission_id = m.mission_id AND l.tenant_id = m.tenant_id
                WHERE m.execution_state = 'WAITING_APPROVAL'
                  AND a.status IN ('APPROVED', 'USED')
                  AND (l.expires_at IS NULL OR l.expires_at <= ?)
                  AND (
                      COALESCE(m.policy_state, '') NOT IN ('KILL_SWITCH_ACTIVE', 'ACTION_TYPE_OFF')
                      OR m.updated_at <= ?
                  )
            ) q
            ORDER BY q.is_paused ASC, q.tenant_rank ASC, q.updated_at ASC
            LIMIT ?
            """,
            (now, now - 5.0, lim),
        )

        # Bucket 2: Crashed RUNNING or pending QUEUED missions
        _collect_bucket(
            """
            SELECT m.mission_id, m.tenant_id, m.company_id
            FROM durable_missions m
            LEFT JOIN durable_mission_leases l
                ON l.mission_id = m.mission_id AND l.tenant_id = m.tenant_id
            WHERE m.execution_state IN ('QUEUED', 'RUNNING')
              AND (l.expires_at IS NULL OR l.expires_at <= ?)
            ORDER BY m.updated_at ASC
            LIMIT ?
            """,
            (now, lim),
        )

        # Bucket 3: Mid-send crash drafts still marked WAITING_APPROVAL
        _collect_bucket(
            """
            SELECT m.mission_id, m.tenant_id, m.company_id
            FROM durable_missions m
            INNER JOIN email_drafts d
                ON d.draft_id = m.draft_id AND d.tenant_id = m.tenant_id
            LEFT JOIN durable_mission_leases l
                ON l.mission_id = m.mission_id AND l.tenant_id = m.tenant_id
            WHERE m.execution_state = 'WAITING_APPROVAL'
              AND d.status IN ('SENDING', 'SENT')
              AND (l.expires_at IS NULL OR l.expires_at <= ?)
            ORDER BY m.updated_at ASC
            LIMIT ?
            """,
            (now, lim),
        )

        attempted = 0
        for mid, tid, cid in candidates:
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
