"""
ZONATA Agent Factory — API Layer (Phase 2 & Phase 3 Routes)
Mounted at /api/v8/agent-factory/...
Implements RFC 9457 error contracts, idempotency, tenant validation, and evidence tracking.
"""

from __future__ import annotations
import logging
import os
import time
import json
import uuid
import hashlib
from typing import Dict, List, Optional, Any, Tuple

from agent_factory.ports import Principal, Resource, Decision, EvidenceEvent
from agent_factory.adapters.zonata import (
    ZonataAuthorityAdapter, ZonataEvidenceAdapter,
    ZonataKillSwitchAdapter, ZonataPolicyAdapter,
    ZonataApprovalAdapter, ZonataRuntimeAdapter,
    ZonataWorkforceAdapter, ZonataDlpAdapter,
)
from agent_factory.domain.transition import (
    transition, TransitionContext, InvalidTransitionError, TransitionForbiddenError
)
from agent_factory.control.orchestrator import DbQueueOrchestrator
from agent_factory.templates.loader import TemplateLoader, TemplateManifest
from agent_factory.roles.requirement_analyst import RequirementAnalyst
from agent_factory.spec.validator import SpecValidator
from agent_factory.spec.calculator import compute_permission_profile
from agent_factory.control.planner import (
    plan, next_ready, propagate_failure, batch_verdict, compile_team_manifest, PlanError
)
from agent_factory.control.quotas import (
    reserve_quota, release_quota, get_quota_status
)
from agent_factory.cert.gates import evaluate
from agent_factory.cert.bundle import CertificationBundleManager
from agent_factory.qa.runner import QARunner
from agent_factory.build.pipeline import SingleAgentPipeline
from agent_factory.registry.release_manager import (
    ReleaseManager, SelfApprovalBlockedError, AtomicPublishFailedError
)
from agent_factory.registry.provisioner import WorkforceProvisioner
from agent_factory.monitor.service import MonitoringService, MonitoringError
from agent_factory.domain.lifecycle import LifecycleManager, LifecycleError, UpgradeRegressionError
from agent_factory.adapters.fakes import FakeApprovalPort, FakeRuntimePort, FakeWorkforcePort

# Feature Flag
def is_af_enabled() -> bool:
    return os.environ.get("AF_ENABLED", "1") in ("1", "true", "TRUE", "yes")


def _is_strict_runtime_env() -> bool:
    env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").strip().lower()
    return (
        env in ("staging", "production", "prod")
        or os.environ.get("ZONATA_STRICT_AUTH") == "1"
        or os.environ.get("ZONATA_PRODUCTION") == "1"
    )


def assert_no_fake_agent_factory_ports(router: "AgentFactoryRouter") -> None:
    """Fail closed at startup if any Agent Factory port uses a Fake* adapter in staging/production."""
    port_names = ("authority", "evidence", "killswitch", "policy", "approval", "runtime", "workforce")
    fakes_found: List[str] = []
    for name in port_names:
        adapter = getattr(router, name, None)
        if adapter is None or isinstance(adapter, (FakeApprovalPort, FakeRuntimePort, FakeWorkforcePort)) or "Fake" in type(adapter).__name__:
            fakes_found.append(f"{name}={type(adapter).__name__ if adapter is not None else 'None'}")
    if fakes_found and _is_strict_runtime_env():
        raise RuntimeError(
            "Agent Factory refuses to start with fake adapters in staging/production: "
            + ", ".join(fakes_found)
        )


class AgentFactoryRouter:
    def __init__(self, db_conn_factory=None, ledger_file: Optional[str] = None, allow_fake_override: bool = False, initialize_schema: bool = True):
        self.db_conn_factory = db_conn_factory
        if initialize_schema:
            self._ensure_schema()
        self.authority = ZonataAuthorityAdapter()
        self.evidence = ZonataEvidenceAdapter(ledger_file=ledger_file)
        self.killswitch = ZonataKillSwitchAdapter()
        self.policy = ZonataPolicyAdapter()
        self.dlp = ZonataDlpAdapter()
        self.orchestrator = DbQueueOrchestrator(db_conn_factory=db_conn_factory)
        self.template_loader = TemplateLoader()
        if initialize_schema:
            try:
                with self._get_connection() as conn:
                    self.template_loader.sync_to_db(conn)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "Agent Factory template sync skipped: %s: %s", type(exc).__name__, exc
                )
        self.requirement_analyst = RequirementAnalyst(self.template_loader)
        self.validator = SpecValidator()
        self.qa_runner = QARunner()
        self.cert_manager = CertificationBundleManager(db_conn_factory=self._get_connection, evidence_port=self.evidence)
        if allow_fake_override and not _is_strict_runtime_env():
            self.approval = FakeApprovalPort()
            self.runtime = FakeRuntimePort()
            self.workforce = FakeWorkforcePort()
        else:
            self.approval = ZonataApprovalAdapter()
            self.runtime = ZonataRuntimeAdapter(db_conn_factory=self._get_connection)
            self.workforce = ZonataWorkforceAdapter()
        self.single_pipeline = SingleAgentPipeline(
            db_conn_factory=self._get_connection,
            authority_port=self.authority,
            evidence_port=self.evidence,
            killswitch_port=self.killswitch,
            runtime_port=self.runtime,
        )
        self.release_manager = ReleaseManager(
            db_conn_factory=self._get_connection,
            evidence_port=self.evidence,
            approval_port=self.approval,
            runtime_port=self.runtime,
            workforce_port=self.workforce
        )
        self.provisioner = WorkforceProvisioner(
            db_conn_factory=self._get_connection,
            evidence_port=self.evidence,
            workforce_port=self.workforce
        )
        self.monitoring = MonitoringService(
            db_conn_factory=self._get_connection,
            evidence_port=self.evidence
        )
        self.lifecycle = LifecycleManager(
            db_conn_factory=self._get_connection,
            evidence_port=self.evidence,
            authority_port=self.authority,
            runtime_port=self.runtime
        )

    def _get_connection(self):
        if self.db_conn_factory:
            return self.db_conn_factory()
        from core.db import db
        return db.get_connection()

    def _ensure_schema(self) -> None:
        """Ensure Agent Factory tables exist when running against the shared control-plane DB."""
        logger = logging.getLogger(__name__)
        try:
            with self._get_connection() as conn:
                raw_dialect = getattr(conn, "dialect", None)
                if raw_dialect is None:
                    try:
                        from core.db import db as _db
                        raw_dialect = getattr(_db, "dialect", None)
                    except Exception:
                        raw_dialect = None
                if raw_dialect is None:
                    raw_dialect = "sqlite" if "sqlite" in type(conn).__module__.lower() else "postgresql"
                dialect = str(getattr(raw_dialect, "value", raw_dialect) or "sqlite").lower()
                is_pg = dialect.startswith("postgres")

                if is_pg:
                    cur = conn.execute(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = current_schema() AND tablename = 'af_template'"
                    )
                    if cur.fetchone():
                        return
                    sql_path = os.path.join(os.path.dirname(__file__), "../../migrations/pg/0013_agent_factory_core.sql")
                    if not os.path.exists(sql_path):
                        logger.warning("Agent Factory PG migration missing: %s", sql_path)
                        return
                    from migrations.migration_manager import split_sql_statements
                    # PostgreSQL 13+ (including PG 16 & Neon) has gen_random_uuid() in core;
                    # skip CREATE EXTENSION pgcrypto when it is already available so non-superuser
                    # DB owners do not fail with "permission denied to create extension pgcrypto".
                    has_gen_uuid = False
                    try:
                        proc_row = conn.execute("SELECT to_regprocedure('gen_random_uuid()')").fetchone()
                        has_gen_uuid = bool(proc_row and proc_row[0])
                    except Exception:
                        try:
                            conn.rollback()
                        except Exception:
                            pass
                    with open(sql_path, "r", encoding="utf-8") as f:
                        statements = split_sql_statements(f.read(), dialect="postgresql")
                    import re as _re
                    for stmt in statements:
                        if has_gen_uuid and "create extension" in stmt.lower() and "pgcrypto" in stmt.lower():
                            continue
                        # Strip SQL block/line comments to detect comment-only chunks;
                        # psycopg2 raises ProgrammingError("can't execute an empty query")
                        # on comment-only statements, which would roll back the entire DDL tx.
                        code_only = _re.sub(r"/\*.*?\*/", "", stmt, flags=_re.DOTALL)
                        code_only = "\n".join(
                            ln for ln in code_only.splitlines()
                            if ln.strip() and not ln.strip().startswith("--")
                        ).strip()
                        if not code_only:
                            continue
                        conn.execute(stmt)
                    if hasattr(conn, "commit"):
                        conn.commit()
                    return

                cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='af_request'")
                if cur.fetchone():
                    return
                sql_path = os.path.join(os.path.dirname(__file__), "../../migrations/sqlite/0013_agent_factory_core.sql")
                if os.path.exists(sql_path):
                    with open(sql_path, "r", encoding="utf-8") as f:
                        conn.executescript(f.read())
                    conn.commit()
        except Exception as exc:
            logger.warning(
                "Agent Factory schema initialization failed: %s: %s", type(exc).__name__, exc
            )
            print(
                f"[!] Agent Factory schema initialization failed: {type(exc).__name__}: {exc}",
                flush=True,
            )

    def _error(self, code: str, title: str, status: int, detail: str, req_id: str) -> Dict[str, Any]:
        return {
            "type": f"https://zonata.ai/errors/{code.lower()}",
            "title": title,
            "status": status,
            "code": code,
            "detail": detail,
            "correlation_id": req_id,
            "errors": []
        }

    def dispatch(
        self,
        method: str,
        path: str,
        headers: Dict[str, str],
        body_bytes: bytes,
        auth_context: Optional[Dict[str, Any]] = None
    ) -> Tuple[int, Dict[str, Any], Dict[str, str]]:
        norm_headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        req_id = norm_headers.get("x-request-id") or f"req_af_{uuid.uuid4().hex[:10]}"
        res_headers = {"X-Request-ID": req_id}

        # Health & Readiness routes do not require authentication or feature flags
        if path in ("/api/v8/agent-factory/health", "/health"):
            return 200, {
                "status": "HEALTHY",
                "service": "zonata.agent_factory",
                "version": "1.0.0",
                "af_enabled": is_af_enabled(),
                "time": time.time()
            }, res_headers

        if path in ("/api/v8/agent-factory/ready", "/ready"):
            return 200, {
                "ready": True,
                "af_enabled": is_af_enabled(),
                "orchestrator": "DbQueueOrchestrator",
                "sandbox_tiers_available": ["T0"],
                "real_model_profile_required": False
            }, res_headers

        if not is_af_enabled():
            return 503, self._error("AF-DISABLED", "Agent Factory Disabled", 503, "Feature flag AF_ENABLED is false", req_id), res_headers

        # Authentication & authoritative tenant/company resolution
        raw_auth = auth_context if isinstance(auth_context, dict) else {}
        from_http = norm_headers.get("x-from-http-server") == "1"
        if (from_http or _is_strict_runtime_env()) and not raw_auth:
            return 401, self._error("AF-UNAUTHORIZED", "Unauthorized", 401, "Verified authentication context is required", req_id), res_headers

        auth_context = raw_auth
        hdr_tenant = norm_headers.get("x-tenant-id")
        hdr_user = norm_headers.get("x-user-id")
        hdr_company = norm_headers.get("x-company-id")

        if auth_context:
            tenant_id = auth_context.get("tenant_id")
            principal_id = auth_context.get("user_id") or auth_context.get("principal_id")
            company_id = auth_context.get("company_id") or hdr_company
            if hdr_tenant and tenant_id and hdr_tenant != tenant_id:
                return 403, self._error("AF-FORBIDDEN", "Tenant Header Mismatch", 403, "X-Tenant-ID conflicts with verified token", req_id), res_headers
            if hdr_company and auth_context.get("company_id") and hdr_company != auth_context.get("company_id"):
                return 403, self._error("AF-FORBIDDEN", "Company Header Mismatch", 403, "X-Company-ID conflicts with verified company context", req_id), res_headers
            if hdr_user and principal_id and hdr_user != principal_id:
                return 403, self._error("AF-FORBIDDEN", "Principal Header Mismatch", 403, "X-User-ID conflicts with verified token", req_id), res_headers
        else:
            tenant_id = hdr_tenant
            principal_id = hdr_user
            company_id = hdr_company

        if not tenant_id or not principal_id:
            return 401, self._error("AF-UNAUTHORIZED", "Unauthorized", 401, "Valid credentials required", req_id), res_headers

        if not company_id:
            return 404, self._error("AF-TENANT-MISMATCH", "Company Not Found", 404, "Company context is required", req_id), res_headers

        raw_roles = auth_context.get("roles")
        if not raw_roles and auth_context.get("role"):
            raw_roles = [str(auth_context.get("role")).lower()]
        elif isinstance(raw_roles, list):
            raw_roles = [str(r).lower() for r in raw_roles]
        elif auth_context:
            raw_roles = ["employee"]
        else:
            raw_roles = ["owner"] if "owner" in principal_id else ["employee"]

        raw_ptype = str(auth_context.get("principal_type") or "").upper()
        if raw_ptype in ("AGENT", "AI_EMPLOYEE"):
            p_kind = "ai_employee"
        elif raw_ptype == "HUMAN":
            p_kind = "human_owner"
        else:
            p_kind = "ai_employee" if "emp." in principal_id else "human_owner"

        principal = Principal(
            principal_id=principal_id,
            tenant_id=tenant_id,
            company_id=company_id,
            kind=p_kind,
            roles=raw_roles,
        )

        def _require_human_approver():
            if auth_context:
                if principal.kind in ("ai_employee", "agent"):
                    return 403, self._error("AF-FORBIDDEN", "Human Approver Required", 403, "Non-human principals cannot perform governance approvals or deployments", req_id), res_headers
                allowed_roles = {"owner", "executive", "global_admin", "admin", "release_approver"}
                if not any(r in allowed_roles for r in principal.roles):
                    return 403, self._error("AF-FORBIDDEN", "Insufficient Role", 403, "Requires OWNER, EXECUTIVE, or ADMIN role", req_id), res_headers
            return None

        try:
            body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
        except Exception:
            return 400, self._error("AF-VALIDATION", "Invalid JSON", 400, "Request body must be valid JSON", req_id), res_headers

        if not isinstance(body, dict):
            return 400, self._error("AF-VALIDATION", "Invalid JSON Object", 400, "Request body must be a JSON object", req_id), res_headers

        if body.get("tenant_id") and body.get("tenant_id") != tenant_id:
            return 403, self._error("AF-TENANT-MISMATCH", "Tenant Body Mismatch", 403, "Body tenant_id conflicts with authenticated tenant", req_id), res_headers
        if body.get("company_id") and body.get("company_id") != company_id:
            return 403, self._error("AF-TENANT-MISMATCH", "Company Body Mismatch", 403, "Body company_id conflicts with authenticated company", req_id), res_headers

        # ----------------- ROUTE 0: POST /agents/request (End-to-End Orchestrated Flow) -----------------
        if method == "POST" and path == "/api/v8/agent-factory/agents/request":
            nl = (body.get("request_text") or body.get("natural_language") or "").strip()
            if len(nl) < 10 or len(nl) > 20000:
                return 422, self._error("AF-VALIDATION", "Invalid Specification Length", 422, "request_text must be 10-20000 characters", req_id), res_headers
            if self.killswitch.is_killed("TENANT", tenant_id, tenant_id):
                return 423, self._error("AF-KILLED", "Tenant Execution Killed", 423, "KillSwitch is active for this tenant", req_id), res_headers

            requested_creator = body.get("created_by")
            if requested_creator and requested_creator != principal.principal_id:
                return 403, self._error("AF-FORBIDDEN", "Creator Identity Spoofing", 403, "created_by must match authenticated caller", req_id), res_headers
            builder_id = principal.principal_id
            evaluator_id = body.get("evaluator_id") or "principal.evaluator.qa"
            if evaluator_id == builder_id:
                return 403, self._error("AF-INDEPENDENCE", "Independent Evaluator Required", 403, "evaluator_id must differ from builder", req_id), res_headers
            channel = body.get("channel", "production")
            template_ref = body.get("template_ref")
            budget_cap = float(body.get("budget_cap_usd", 10.0))
            idempotency_key = norm_headers.get("idempotency-key") or f"idem_{uuid.uuid4().hex[:12]}"
            request_id = f"req_af_{uuid.uuid4().hex[:12]}"
            now = time.time()

            try:
                scanned_nl = self.dlp.scan_input(nl, tenant_id=tenant_id)
            except PermissionError as dlp_err:
                return 403, self._error("AF-DLP-BLOCKED", "Request Blocked by DLP Firewall", 403, str(dlp_err), req_id), res_headers

            try:
                with self._get_connection() as conn:
                    risk_tier = self.policy.evaluate_risk([], [], [])
                    conn.execute("""
                        INSERT INTO af_request (
                            id, tenant_id, company_id, requester_principal_id, requester_kind,
                            mode, template_ref, natural_language, status, risk_tier, budget_cap_usd,
                            spent_usd, idempotency_key, correlation_id, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 'single', ?, ?, 'ANALYSING', ?, ?, 0.0, ?, ?, ?, ?)
                    """, (
                        request_id, tenant_id, company_id, builder_id, principal.kind,
                        template_ref, scanned_nl, risk_tier, budget_cap,
                        idempotency_key, req_id, now, now
                    ))
                    conn.commit()

                build_res = self.single_pipeline.run(
                    request_id=request_id,
                    tenant_id=tenant_id,
                    company_id=company_id,
                    principal_id=builder_id,
                )
                ver_id = build_res["agent_version_id"]
                agt_id = build_res["agent_id"]

                with self._get_connection() as conn:
                    v_row = conn.execute(
                        "SELECT spec, risk_tier FROM af_agent_version WHERE tenant_id = ? AND id = ?",
                        (tenant_id, ver_id),
                    ).fetchone()
                    raw_spec = json.loads(v_row[0])
                    v_risk = v_row[1]

                ev_dict = self.qa_runner.run_evaluations(
                    raw_spec, ver_id, risk_tier=v_risk, evaluator_id=evaluator_id, builder_id=builder_id
                )
                gate_res = evaluate(v_risk, ev_dict)
                if not gate_res["all_mandatory_passed"]:
                    failed_gates = [g["gate"] for g in gate_res["gates"] if not g["passed"] and g["mandatory"]]
                    return 422, self._error("AF-GATE-FAILED", "Mandatory Certification Gates Failed", 422, f"Failed gates: {failed_gates}", req_id), res_headers

                cert_res = self.cert_manager.build_and_seal_bundle(
                    tenant_id=tenant_id,
                    subject_kind="agent_version",
                    agent_version_id=ver_id,
                    batch_id=None,
                    gate_results=gate_res,
                    issued_by=evaluator_id,
                )
                rel_res = self.release_manager.submit_release(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    subject_kind="agent_version",
                    subject_id=ver_id,
                    certification_id=cert_res["certification_id"],
                    submitted_by=builder_id,
                    channel=channel,
                )
                res_headers["X-Evidence-Id"] = rel_res["evidence_id"]
                return 201, {
                    "request_id": request_id,
                    "build_id": build_res["build_id"],
                    "agent_id": agt_id,
                    "agent_version_id": ver_id,
                    "certification_id": cert_res["certification_id"],
                    "release_id": rel_res["release_id"],
                    "approval_id": rel_res["approval_id"],
                    "status": "PENDING_APPROVAL",
                    "evidence_id": rel_res["evidence_id"],
                }, res_headers
            except Exception as e:
                return 422, self._error("AF-PIPELINE-ERROR", "Agent Request Pipeline Failed", 422, str(e), req_id), res_headers

        # ----------------- ROUTE 1: POST /requests -----------------
        if method == "POST" and path == "/api/v8/agent-factory/requests":
            idempotency_key = norm_headers.get("idempotency-key")
            if not idempotency_key:
                return 400, self._error("AF-VALIDATION", "Missing Idempotency-Key", 400, "Idempotency-Key header is required", req_id), res_headers

            mode = body.get("mode", "single")
            nl = body.get("natural_language", "")
            if len(nl) < 10 or len(nl) > 20000:
                return 422, self._error("AF-VALIDATION", "Invalid Specification Length", 422, "natural_language must be 10-20000 characters", req_id), res_headers
            try:
                nl = self.dlp.scan_input(nl, tenant_id=tenant_id)
            except PermissionError as dlp_err:
                return 403, self._error("AF-DLP-BLOCKED", "Request Blocked by DLP Firewall", 403, str(dlp_err), req_id), res_headers

            budget_cap = body.get("budget_cap_usd", 10.0)
            now = time.time()
            request_id = f"req_af_{uuid.uuid4().hex[:12]}"

            with self._get_connection() as conn:
                # Check idempotency replay
                cur = conn.execute("SELECT id, status, natural_language FROM af_request WHERE tenant_id = ? AND idempotency_key = ?", (tenant_id, idempotency_key))
                existing = cur.fetchone()
                if existing:
                    if existing[2] == nl:
                        res_headers["Idempotent-Replay"] = "true"
                        return 200, {"request_id": existing[0], "status": existing[1], "replayed": True}, res_headers
                    return 409, self._error("AF-IDEMPOTENCY-MISMATCH", "Idempotency Conflict", 409, "Different payload with same Idempotency-Key", req_id), res_headers

                # Check killswitch
                if self.killswitch.is_killed("TENANT", tenant_id, tenant_id):
                    return 423, self._error("AF-KILLED", "Tenant Execution Killed", 423, "KillSwitch is active for this tenant", req_id), res_headers

                # Compute risk tier
                risk_tier = self.policy.evaluate_risk([], [], [])

                # Insert request in initial state
                conn.execute("""
                    INSERT INTO af_request (
                        id, tenant_id, company_id, requester_principal_id, requester_kind,
                        mode, natural_language, status, risk_tier, budget_cap_usd,
                        spent_usd, idempotency_key, correlation_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'REQUESTED', ?, ?, 0.0, ?, ?, ?, ?)
                """, (
                    request_id, tenant_id, company_id, principal.principal_id, principal.kind,
                    mode, nl, risk_tier, budget_cap, idempotency_key, req_id, now, now
                ))

                # Transition helper records evidence and lifecycle event
                t_ctx = TransitionContext(
                    tenant_id=tenant_id,
                    principal=principal,
                    conn=conn,
                    authority_port=self.authority,
                    evidence_port=self.evidence,
                    killswitch_port=self.killswitch,
                    meta={"correlation_id": req_id}
                )
                evidence_id = transition(
                    t_ctx, "request", request_id, "ANALYSING",
                    reason="Initial manufacturing intake",
                    expect_from="REQUESTED",
                    payload_hashes={"nl_sha256": hashlib.sha256(nl.encode()).hexdigest()}
                )
                conn.commit()

            res_headers["X-Evidence-Id"] = evidence_id
            res_headers["Location"] = f"/api/v8/agent-factory/requests/{request_id}"
            return 202, {
                "request_id": request_id,
                "status": "ANALYSING",
                "risk_tier": risk_tier,
                "evidence_id": evidence_id
            }, res_headers

        # ----------------- ROUTE 2: GET /requests -----------------
        if method == "GET" and path == "/api/v8/agent-factory/requests":
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, mode, status, risk_tier, budget_cap_usd, spent_usd, created_at FROM af_request WHERE tenant_id = ? ORDER BY created_at DESC LIMIT 50",
                    (tenant_id,)
                )
                items = [
                    {"id": r[0], "mode": r[1], "status": r[2], "risk_tier": r[3], "budget_cap_usd": r[4], "spent_usd": r[5], "created_at": r[6]}
                    for r in cur.fetchall()
                ]
            return 200, {"items": items}, res_headers

        # ----------------- ROUTE 3: POST /requests/{id}/clarifications -----------------
        if method == "POST" and "/clarifications" in path:
            req_target_id = path.replace("/api/v8/agent-factory/requests/", "").replace("/clarifications", "")
            answers = body.get("answers", {})
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, status, natural_language FROM af_request WHERE tenant_id = ? AND id = ?", (tenant_id, req_target_id))
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Request Not Found", 404, f"Request {req_target_id} not found", req_id), res_headers

                # Record clarification evidence
                ev_id = self.evidence.append_event(EvidenceEvent(
                    subject_kind="request",
                    subject_id=req_target_id,
                    event_type="request.clarification_answered",
                    actor=principal.principal_id,
                    payload_hashes={"answers_sha256": hashlib.sha256(json.dumps(answers).encode()).hexdigest()},
                    timestamp=time.time(),
                    tenant_id=tenant_id
                ))
            res_headers["X-Evidence-Id"] = ev_id
            return 200, {
                "request_id": req_target_id,
                "clarifications_recorded": True,
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 4: POST /requests/{id}/analyze -----------------
        if method == "POST" and path.endswith("/analyze"):
            req_target_id = path.replace("/api/v8/agent-factory/requests/", "").replace("/analyze", "")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, natural_language, template_ref, mode, status FROM af_request WHERE tenant_id = ? AND id = ?", (tenant_id, req_target_id))
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Request Not Found", 404, f"Request {req_target_id} not found", req_id), res_headers

                # Run RequirementAnalyst
                ars = self.requirement_analyst.analyze(
                    request_id=req_target_id,
                    natural_language=row[1],
                    template_ref=row[2],
                    mode=row[3]
                )

                # Persist ARS in af_requirement_spec
                now = time.time()
                ars_json = json.dumps(ars)
                ars_sha256 = hashlib.sha256(ars_json.encode("utf-8")).hexdigest()
                open_q = json.dumps(ars.get("clarifications_needed", []))
                conn.execute("""
                    INSERT INTO af_requirement_spec (
                        id, tenant_id, request_id, version, body,
                        body_sha256, authored_by, open_questions, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    ars["id"], tenant_id, req_target_id, ars["version"], ars_json,
                    ars_sha256, principal.principal_id, open_q, now
                ))

                # Transition to DESIGNING or CLARIFYING
                target_state = "CLARIFYING" if ars["clarifications_needed"] else "DESIGNING"
                t_ctx = TransitionContext(
                    tenant_id=tenant_id,
                    principal=principal,
                    conn=conn,
                    authority_port=self.authority,
                    evidence_port=self.evidence,
                    killswitch_port=self.killswitch,
                    meta={"correlation_id": req_id}
                )
                evidence_id = transition(
                    t_ctx, "request", req_target_id, target_state,
                    reason="Requirement analysis complete",
                    expect_from=row[4],
                    payload_hashes={"ars_id": ars["id"], "risk": ars["risk_tier_inferred"]}
                )
                conn.commit()

            res_headers["X-Evidence-Id"] = evidence_id
            return 200, {
                "request_id": req_target_id,
                "ars": ars,
                "new_status": target_state,
                "evidence_id": evidence_id
            }, res_headers

        # ----------------- ROUTE 5: GET /requests/{id}/estimate -----------------
        if (method == "GET" or method == "POST") and path.endswith("/estimate"):
            req_target_id = path.replace("/api/v8/agent-factory/requests/", "").replace("/estimate", "")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, natural_language, risk_tier, budget_cap_usd FROM af_request WHERE tenant_id = ? AND id = ?", (tenant_id, req_target_id))
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Request Not Found", 404, f"Request {req_target_id} not found", req_id), res_headers

                risk = row[2] or "R1"
                token_est = 15000 if risk in ("R0", "R1") else 35000
                cost_est = 0.25 if risk in ("R0", "R1") else 0.85
                wall_clock_sec = 60 if risk in ("R0", "R1") else 180

                estimate = {
                    "request_id": req_target_id,
                    "estimated_tokens": token_est,
                    "estimated_cost_usd": cost_est,
                    "estimated_wall_clock_seconds": wall_clock_sec,
                    "sandbox_tier_required": "T0",
                    "quota_impact": {
                        "builds": 1,
                        "cost_usd": cost_est
                    }
                }
            return 200, estimate, res_headers

        # ----------------- ROUTE 2B: GET /requests/{id} -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/requests/"):
            req_target_id = path.split("/")[-1]
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, mode, natural_language, status, risk_tier, budget_cap_usd, spent_usd, created_at, updated_at FROM af_request WHERE tenant_id = ? AND id = ?",
                    (tenant_id, req_target_id)
                )
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Request Not Found", 404, f"Request {req_target_id} not found", req_id), res_headers

                cur_lc = conn.execute(
                    "SELECT from_state, to_state, actor, reason, evidence_ledger_id, created_at FROM af_lifecycle_event WHERE tenant_id = ? AND subject_id = ? ORDER BY id ASC",
                    (tenant_id, req_target_id)
                )
                events = [
                    {"from": r[0], "to": r[1], "actor": r[2], "reason": r[3], "evidence_ledger_id": r[4], "at": r[5]}
                    for r in cur_lc.fetchall()
                ]

            return 200, {
                "request_id": row[0],
                "mode": row[1],
                "natural_language": row[2],
                "status": row[3],
                "risk_tier": row[4],
                "budget_cap_usd": row[5],
                "spent_usd": row[6],
                "created_at": row[7],
                "updated_at": row[8],
                "lifecycle_events": events
            }, res_headers

        # ----------------- ROUTE 13: GET /templates -----------------
        if method == "GET" and path == "/api/v8/agent-factory/templates":
            templates = self.template_loader.list_templates()
            return 200, {"items": templates}, res_headers

        # ----------------- ROUTE 14: GET /templates/{name} or /versions -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/templates/"):
            parts = path.replace("/api/v8/agent-factory/templates/", "").split("/")
            tpl_name = parts[0]
            if len(parts) == 1:
                tpl = self.template_loader.resolve(tpl_name)
                if not tpl:
                    return 404, self._error("AF-NOT-FOUND", "Template Not Found", 404, f"Template {tpl_name} not found", req_id), res_headers
                return 200, tpl.to_dict(), res_headers
            elif len(parts) == 2 and parts[1] == "versions":
                tpl_versions = self.template_loader._templates.get(tpl_name, {})
                return 200, {"name": tpl_name, "versions": sorted(list(tpl_versions.keys()))}, res_headers
            elif len(parts) == 3 and parts[1] == "versions":
                ver = parts[2]
                tpl = self.template_loader._templates.get(tpl_name, {}).get(ver)
                if not tpl:
                    return 404, self._error("AF-NOT-FOUND", "Version Not Found", 404, f"Template {tpl_name}@{ver} not found", req_id), res_headers
                return 200, tpl.to_dict(), res_headers

        # ----------------- ROUTE 14B: POST /templates (Propose Template) -----------------
        if method == "POST" and path == "/api/v8/agent-factory/templates":
            tpl_manifest = TemplateManifest(body)
            if not tpl_manifest.name:
                return 422, self._error("AF-VALIDATION", "Invalid Template Manifest", 422, "Template name required", req_id), res_headers
            self.template_loader.register(tpl_manifest)
            try:
                with self._get_connection() as conn:
                    self.template_loader.sync_to_db(conn, tenant_id=tenant_id, created_by=principal.principal_id)
            except Exception:
                pass
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="template",
                subject_id=tpl_manifest.name,
                event_type="template.proposed",
                actor=principal.principal_id,
                payload_hashes={"name": tpl_manifest.name, "version": tpl_manifest.version},
                timestamp=time.time(),
                tenant_id=tenant_id
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 201, {
                "name": tpl_manifest.name,
                "version": tpl_manifest.version,
                "status": "DRAFT",
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 15: POST /templates/{name}/versions/{semver}/submit -----------------
        if method == "POST" and "/submit" in path and "/templates/" in path:
            parts = path.replace("/api/v8/agent-factory/templates/", "").replace("/submit", "").split("/versions/")
            tpl_name = parts[0]
            ver = parts[1] if len(parts) > 1 else "1.0.0"
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="template",
                subject_id=f"{tpl_name}@{ver}",
                event_type="template.submitted_for_review",
                actor=principal.principal_id,
                payload_hashes={"name": tpl_name, "version": ver},
                timestamp=time.time(),
                tenant_id=tenant_id
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 200, {
                "name": tpl_name,
                "version": ver,
                "status": "IN_REVIEW",
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 16: POST /templates/{name}/versions/{semver}/publish -----------------
        if method == "POST" and "/publish" in path and "/templates/" in path:
            approval_id = body.get("approval_id")
            if not approval_id:
                return 400, self._error("AF-VALIDATION", "Approval Required", 400, "approval_id is mandatory to publish a template", req_id), res_headers
            parts = path.replace("/api/v8/agent-factory/templates/", "").replace("/publish", "").split("/versions/")
            tpl_name = parts[0]
            ver = parts[1] if len(parts) > 1 else "1.0.0"
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="template",
                subject_id=f"{tpl_name}@{ver}",
                event_type="template.published",
                actor=principal.principal_id,
                payload_hashes={"name": tpl_name, "version": ver, "approval_id": approval_id},
                timestamp=time.time(),
                tenant_id=tenant_id
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 200, {
                "name": tpl_name,
                "version": ver,
                "status": "PUBLISHED",
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 7: POST /batches -----------------
        if method == "POST" and path == "/api/v8/agent-factory/batches":
            req_target_id = body.get("request_id")
            if not req_target_id:
                return 400, self._error("AF-VALIDATION", "Missing request_id", 400, "request_id is required", req_id), res_headers

            release_policy = body.get("release_policy", "atomic_team")
            items = body.get("items", [])
            raw_edges = body.get("edges", [])

            nodes = [it["agent_key"] for it in items if "agent_key" in it]
            if not nodes or len(nodes) > 500:
                return 422, self._error("AF-VALIDATION", "Invalid Agent Count", 422, "Batch must have between 1 and 500 agents", req_id), res_headers

            edges = [(e[0], e[1], e[2]) for e in raw_edges]
            try:
                batch_plan = plan(nodes, edges, max_parallel=body.get("max_parallel", 4))
            except PlanError as e:
                return 422, self._error("AF-DAG-INVALID", "DAG Validation Failed", 422, str(e), req_id), res_headers

            batch_id = f"bat_{uuid.uuid4().hex[:12]}"
            manifest_json = json.dumps({"nodes": nodes, "edges": raw_edges, "plan": batch_plan})
            manifest_sha256 = hashlib.sha256(manifest_json.encode()).hexdigest()
            now = time.time()

            with self._get_connection() as conn:
                conn.execute("""
                    INSERT INTO af_batch (
                        id, tenant_id, company_id, request_id, release_policy,
                        agent_count, waves, dependency_graph, manifest_sha256,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PLANNED', ?, ?)
                """, (
                    batch_id, tenant_id, company_id, req_target_id, release_policy,
                    len(nodes), len(batch_plan["waves"]), json.dumps(raw_edges),
                    manifest_sha256, now, now
                ))

                for it in items:
                    key = it["agent_key"]
                    item_id = f"bit_{uuid.uuid4().hex[:12]}"
                    req_spec_id = it.get("requirement_spec_id") or f"ars_stub_{key}"
                    conn.execute("""
                        INSERT INTO af_batch_item (
                            id, tenant_id, batch_id, agent_key, role_title,
                            requirement_spec_id, depends_on, wave, status, attempts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0)
                    """, (
                        item_id, tenant_id, batch_id, key, it.get("role_title", key),
                        req_spec_id, json.dumps(batch_plan["requires"].get(key, [])),
                        batch_plan["wave"].get(key, 0)
                    ))
                conn.commit()

            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="batch",
                subject_id=batch_id,
                event_type="batch.planned",
                actor=principal.principal_id,
                payload_hashes={"manifest_sha256": manifest_sha256, "agents": len(nodes)},
                timestamp=now,
                tenant_id=tenant_id
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 202, {
                "batch_id": batch_id,
                "status": "PLANNED",
                "waves": len(batch_plan["waves"]),
                "agent_count": len(nodes),
                "plan": batch_plan,
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 8: GET /batches/{id} -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/batches/") and not path.endswith("/start") and not path.endswith("/cancel"):
            batch_id = path.replace("/api/v8/agent-factory/batches/", "").split("/")[0]
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, status, release_policy, agent_count, waves, dependency_graph, created_at FROM af_batch WHERE tenant_id = ? AND id = ?",
                    (tenant_id, batch_id)
                )
                b_row = cur.fetchone()
                if not b_row:
                    return 404, self._error("AF-NOT-FOUND", "Batch Not Found", 404, f"Batch {batch_id} not found", req_id), res_headers

                cur_it = conn.execute(
                    "SELECT agent_key, role_title, status, wave, attempts, last_error FROM af_batch_item WHERE tenant_id = ? AND batch_id = ?",
                    (tenant_id, batch_id)
                )
                items = [
                    {"agent_key": r[0], "role_title": r[1], "status": r[2], "wave": r[3], "attempts": r[4], "last_error": r[5]}
                    for r in cur_it.fetchall()
                ]

            return 200, {
                "batch_id": b_row[0],
                "status": b_row[1],
                "release_policy": b_row[2],
                "agent_count": b_row[3],
                "waves": b_row[4],
                "items": items
            }, res_headers

        # ----------------- ROUTE 9: POST /batches/{id}/start -----------------
        if method == "POST" and path.endswith("/start") and "/batches/" in path:
            batch_id = path.replace("/api/v8/agent-factory/batches/", "").replace("/start", "")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, status, release_policy, dependency_graph FROM af_batch WHERE tenant_id = ? AND id = ?", (tenant_id, batch_id))
                b_row = cur.fetchone()
                if not b_row:
                    return 404, self._error("AF-NOT-FOUND", "Batch Not Found", 404, f"Batch {batch_id} not found", req_id), res_headers

                # Atomic Quota Reservation
                if not reserve_quota(conn, tenant_id, "builds", amount=1.0):
                    return 429, self._error("AF-QUOTA-EXCEEDED", "Build Quota Exceeded", 429, "Tenant monthly build quota limit reached", req_id), res_headers

                # Update batch status to BUILDING
                conn.execute("UPDATE af_batch SET status = 'BUILDING', updated_at = ? WHERE id = ?", (time.time(), batch_id))

                # Fetch all items to compute next_ready
                cur_it = conn.execute("SELECT agent_key, status, wave, depends_on FROM af_batch_item WHERE batch_id = ?", (batch_id,))
                status_map = {}
                p_requires = {}
                p_wave = {}
                for r in cur_it.fetchall():
                    status_map[r[0]] = r[1]
                    p_wave[r[0]] = r[2]
                    p_requires[r[0]] = json.loads(r[3])

                p_struct = {"requires": p_requires, "wave": p_wave, "max_parallel": 4}
                ready_items = next_ready(p_struct, status_map)

                for rk in ready_items:
                    conn.execute("UPDATE af_batch_item SET status = 'BUILDING' WHERE batch_id = ? AND agent_key = ?", (batch_id, rk))

                conn.commit()

            return 200, {
                "batch_id": batch_id,
                "status": "BUILDING",
                "ready_items": ready_items
            }, res_headers

        # ----------------- ROUTE 10: POST /batches/{id}/cancel -----------------
        if method == "POST" and path.endswith("/cancel") and "/batches/" in path:
            batch_id = path.replace("/api/v8/agent-factory/batches/", "").replace("/cancel", "")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, status FROM af_batch WHERE tenant_id = ? AND id = ?", (tenant_id, batch_id))
                b_row = cur.fetchone()
                if not b_row:
                    return 404, self._error("AF-NOT-FOUND", "Batch Not Found", 404, f"Batch {batch_id} not found", req_id), res_headers

                conn.execute("UPDATE af_batch SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (time.time(), batch_id))
                conn.execute("UPDATE af_batch_item SET status = 'KILLED' WHERE batch_id = ? AND status IN ('PENDING', 'READY', 'BUILDING')", (batch_id,))
                conn.commit()

            return 200, {"batch_id": batch_id, "status": "CANCELLED"}, res_headers

        # ----------------- ROUTE 11: POST /batches/{id}/items/{key}/retry -----------------
        if method == "POST" and "/items/" in path and path.endswith("/retry"):
            parts = path.replace("/api/v8/agent-factory/batches/", "").split("/")
            batch_id = parts[0]
            agent_key = parts[2]
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, status, attempts FROM af_batch_item WHERE tenant_id = ? AND batch_id = ? AND agent_key = ?", (tenant_id, batch_id, agent_key))
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Batch Item Not Found", 404, f"Item {agent_key} not found", req_id), res_headers

                attempts = row[2]
                if attempts >= 3:
                    return 409, self._error("AF-CONFLICT-STATE", "Max Retries Exceeded", 409, f"Item {agent_key} has exceeded 3 attempts", req_id), res_headers

                conn.execute(
                    "UPDATE af_batch_item SET status = 'PENDING', attempts = attempts + 1 WHERE id = ?",
                    (row[0],)
                )
                conn.commit()

            return 200, {
                "batch_id": batch_id,
                "agent_key": agent_key,
                "status": "PENDING",
                "attempt": attempts + 1
            }, res_headers

        # ----------------- ROUTE 12: GET /jobs/{id} -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/jobs/"):
            build_id = path.split("/")[-1]
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, status, worker_id, sandbox_profile, tokens_in, tokens_out, cost_usd, started_at, finished_at, error FROM af_build WHERE tenant_id = ? AND id = ?",
                    (tenant_id, build_id)
                )
                row = cur.fetchone()
                if not row:
                    return 404, self._error("AF-NOT-FOUND", "Job Not Found", 404, f"Build job {build_id} not found", req_id), res_headers

            return 200, {
                "build_id": row[0],
                "status": row[1],
                "worker_id": row[2],
                "sandbox_profile": row[3],
                "tokens": {"in": row[4], "out": row[5]},
                "cost_usd": row[6],
                "started_at": row[7],
                "finished_at": row[8],
                "error": row[9]
            }, res_headers

        # ----------------- ROUTE 19: GET /agent-versions/{id}/evaluations -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/agent-versions/") and path.endswith("/evaluations"):
            ver_id = path.replace("/api/v8/agent-factory/agent-versions/", "").replace("/evaluations", "")
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, subject_kind, dataset_ref, suite, pass_rate, flaky_rate, created_at FROM af_eval_run WHERE tenant_id = ? AND agent_version_id = ?",
                    (tenant_id, ver_id)
                )
                runs = [
                    {"eval_run_id": r[0], "subject_kind": r[1], "dataset_ref": r[2], "suite": r[3], "pass_rate": r[4], "flaky_rate": r[5], "created_at": r[6]}
                    for r in cur.fetchall()
                ]
            return 200, {"agent_version_id": ver_id, "evaluations": runs}, res_headers

        # ----------------- ROUTE 20: GET /agent-versions/{id}/findings -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/agent-versions/") and path.endswith("/findings"):
            ver_id = path.replace("/api/v8/agent-factory/agent-versions/", "").replace("/findings", "")
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, severity, rule_id, status, description, waived_by FROM af_finding WHERE tenant_id = ? AND agent_version_id = ?",
                    (tenant_id, ver_id)
                )
                findings = [
                    {"finding_id": r[0], "severity": r[1], "rule_id": r[2], "status": r[3], "description": r[4], "waived_by": r[5]}
                    for r in cur.fetchall()
                ]
            return 200, {"agent_version_id": ver_id, "findings": findings}, res_headers

        # ----------------- ROUTE 21: POST /findings/{id}/waive -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/findings/") and path.endswith("/waive"):
            finding_id = path.replace("/api/v8/agent-factory/findings/", "").replace("/waive", "")
            reason = body.get("reason", "Accepted risk")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, severity, status FROM af_finding WHERE tenant_id = ? AND id = ?", (tenant_id, finding_id))
                f_row = cur.fetchone()
                if not f_row:
                    return 404, self._error("AF-NOT-FOUND", "Finding Not Found", 404, f"Finding {finding_id} not found", req_id), res_headers

                # Critical and High findings CANNOT be waived
                if f_row[1] in ("critical", "high"):
                    return 409, self._error("AF-FINDING-NOT-WAIVABLE", "Finding Not Waivable", 409, f"Severity '{f_row[1]}' cannot be waived", req_id), res_headers

                conn.execute(
                    "UPDATE af_finding SET status = 'WAIVED', waived_by = ?, waive_reason = ? WHERE id = ?",
                    (principal.principal_id, reason, finding_id)
                )
                conn.commit()

            return 200, {"finding_id": finding_id, "status": "WAIVED", "waived_by": principal.principal_id}, res_headers

        # ----------------- ROUTE 22: GET /agent-versions/{id}/certification -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/agent-versions/") and path.endswith("/certification"):
            ver_id = path.replace("/api/v8/agent-factory/agent-versions/", "").replace("/certification", "")
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, gate_policy_version, gate_results, all_mandatory_passed, bundle_artifact_id, evidence_ledger_ref, issued_by, issued_at FROM af_certification WHERE tenant_id = ? AND agent_version_id = ?",
                    (tenant_id, ver_id)
                )
                c_row = cur.fetchone()
                if not c_row:
                    return 404, self._error("AF-NOT-FOUND", "Certification Not Found", 404, f"No certification found for {ver_id}", req_id), res_headers

            return 200, {
                "certification_id": c_row[0],
                "agent_version_id": ver_id,
                "gate_policy_version": c_row[1],
                "gate_results": json.loads(c_row[2]),
                "all_mandatory_passed": bool(c_row[3]),
                "bundle_artifact_id": c_row[4],
                "evidence_ledger_ref": c_row[5],
                "issued_by": c_row[6],
                "issued_at": c_row[7]
            }, res_headers

        # ----------------- ROUTE 22B: POST /agent-versions/{id}/certify -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agent-versions/") and path.endswith("/certify"):
            ver_id = path.replace("/api/v8/agent-factory/agent-versions/", "").replace("/certify", "")
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, agent_id, semver, spec, risk_tier FROM af_agent_version WHERE tenant_id = ? AND id = ?",
                    (tenant_id, ver_id)
                )
                v_row = cur.fetchone()
                if not v_row:
                    return 404, self._error("AF-NOT-FOUND", "Agent Version Not Found", 404, f"Version {ver_id} not found", req_id), res_headers

                raw_spec = json.loads(v_row[3])
                risk_tier = v_row[4]

                # Run QA evaluations
                ev_dict = self.qa_runner.run_evaluations(raw_spec, ver_id, risk_tier=risk_tier)
                gate_res = evaluate(risk_tier, ev_dict)

                if not gate_res["all_mandatory_passed"]:
                    failed_gates = [g["gate"] for g in gate_res["gates"] if not g["passed"] and g["mandatory"]]
                    return 422, self._error("AF-GATE-FAILED", "Mandatory Certification Gates Failed", 422, f"Failed gates: {failed_gates}", req_id), res_headers

                # Build and seal certification bundle
                cert_res = self.cert_manager.build_and_seal_bundle(
                    tenant_id=tenant_id,
                    subject_kind="agent_version",
                    agent_version_id=ver_id,
                    batch_id=None,
                    gate_results=gate_res,
                    issued_by=principal.principal_id
                )

            res_headers["X-Evidence-Id"] = cert_res["evidence_ledger_ref"]
            return 200, {
                "certification_id": cert_res["certification_id"],
                "agent_version_id": ver_id,
                "status": "CERTIFIED",
                "bundle_sha256": cert_res["bundle_sha256"],
                "evidence_id": cert_res["evidence_ledger_ref"]
            }, res_headers

        # ----------------- ROUTE 23: POST /releases -----------------
        if method == "POST" and path == "/api/v8/agent-factory/releases":
            subject_kind = body.get("subject_kind", "agent_version")
            subject_id = body.get("subject_id")
            cert_id = body.get("certification_id")
            channel = body.get("channel", "production")
            if not subject_id or not cert_id:
                return 400, self._error("AF-VALIDATION", "Missing Required Parameters", 400, "subject_id and certification_id required", req_id), res_headers

            try:
                res_obj = self.release_manager.submit_release(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    certification_id=cert_id,
                    submitted_by=principal.principal_id,
                    channel=channel
                )
                res_headers["X-Evidence-Id"] = res_obj["evidence_id"]
                return 201, res_obj, res_headers
            except Exception as e:
                return 422, self._error("AF-RELEASE-ERROR", "Release Submission Failed", 422, str(e), req_id), res_headers

        # ----------------- ROUTE 24: POST /releases/{id}/decision (and /decide) -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/releases/") and (path.endswith("/decision") or path.endswith("/decide")):
            denied = _require_human_approver()
            if denied:
                return denied
            rel_id = path.replace("/api/v8/agent-factory/releases/", "")
            rel_id = rel_id[:-len("/decision")] if rel_id.endswith("/decision") else rel_id[:-len("/decide")]
            decision = str(body.get("decision", "APPROVED")).upper()
            if decision not in ("APPROVED", "REJECTED"):
                return 400, self._error("AF-VALIDATION", "Invalid Decision", 400, "decision must be APPROVED or REJECTED", req_id), res_headers
            decider_override = body.get("decider_id")
            if decider_override and decider_override != principal.principal_id:
                return 403, self._error("AF-FORBIDDEN", "Decider Identity Mismatch", 403, "Authenticated caller must match decider_id", req_id), res_headers
            try:
                dec_res = self.release_manager.decide_release(
                    tenant_id=tenant_id,
                    release_id=rel_id,
                    decision=decision,
                    decided_by=principal.principal_id
                )
                if decision == "APPROVED" and body.get("auto_deploy"):
                    with self._get_connection() as conn:
                        r_row = conn.execute(
                            "SELECT subject_kind, agent_version_id, batch_id, channel FROM af_release WHERE tenant_id = ? AND id = ?",
                            (tenant_id, rel_id),
                        ).fetchone()
                        if r_row and r_row[0] == "agent_version" and r_row[1]:
                            ver_id = r_row[1]
                            now = time.time()
                            cur_v = conn.execute("SELECT agent_id FROM af_agent_version WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id))
                            v_res = cur_v.fetchone()
                            if v_res:
                                agt_id = v_res[0]
                                conn.execute("UPDATE af_agent_version SET status = 'PUBLISHED' WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id))
                                conn.execute("UPDATE af_agent SET active_version_id = ?, lifecycle = 'ACTIVE', updated_at = ? WHERE tenant_id = ? AND id = ?", (ver_id, now, tenant_id, agt_id))
                                conn.commit()
                                inst_id = self.runtime.deploy_agent(
                                    tenant_id=tenant_id,
                                    agent_id=agt_id,
                                    agent_version_id=ver_id,
                                    channel=r_row[3] or "production",
                                    traffic_percent=100,
                                )
                                dec_res["deployed"] = True
                                dec_res["instance_id"] = inst_id
                                dec_res["agent_id"] = agt_id
                                dec_res["agent_version_id"] = ver_id
                res_headers["X-Evidence-Id"] = dec_res["evidence_id"]
                return 200, dec_res, res_headers
            except SelfApprovalBlockedError as e:
                return 403, self._error("AF-SELF-APPROVAL", "Self-Approval Forbidden", 403, str(e), req_id), res_headers
            except Exception as e:
                return 400, self._error("AF-RELEASE-ERROR", "Decision Error", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 25B: POST /deployments (Certified + Approved Gate) -----------------
        if method == "POST" and path == "/api/v8/agent-factory/deployments":
            denied = _require_human_approver()
            if denied:
                return denied
            agt_id = body.get("agent_id")
            ver_id = body.get("agent_version_id")
            channel = body.get("channel", "production")
            traffic_percent = int(body.get("traffic_percent", 100))
            if not agt_id or not ver_id:
                return 400, self._error("AF-VALIDATION", "Missing Parameters", 400, "agent_id and agent_version_id are required", req_id), res_headers
            if self.killswitch.is_killed("TENANT", tenant_id, tenant_id) or self.killswitch.is_killed("AGENT", agt_id, tenant_id):
                return 423, self._error("AF-KILLED", "Deployment Halted", 423, "KillSwitch active", req_id), res_headers
            with self._get_connection() as conn:
                agt_row = conn.execute(
                    "SELECT lifecycle FROM af_agent WHERE tenant_id = ? AND id = ?",
                    (tenant_id, agt_id),
                ).fetchone()
                if not agt_row:
                    return 404, self._error("AF-NOT-FOUND", "Agent Not Found", 404, f"Agent {agt_id} not found", req_id), res_headers
                if agt_row[0] in ("RETIRED", "SUSPENDED"):
                    return 403, self._error("AF-INACTIVE", "Agent Not Deployable", 403, f"Agent lifecycle is {agt_row[0]}", req_id), res_headers
                v_row = conn.execute(
                    "SELECT id, status FROM af_agent_version WHERE tenant_id = ? AND agent_id = ? AND id = ?",
                    (tenant_id, agt_id, ver_id),
                ).fetchone()
                if not v_row:
                    return 404, self._error("AF-NOT-FOUND", "Agent Version Not Found", 404, f"Version {ver_id} not found for agent {agt_id}", req_id), res_headers
                cert_row = conn.execute(
                    "SELECT id, all_mandatory_passed FROM af_certification WHERE tenant_id = ? AND agent_version_id = ? AND all_mandatory_passed = 1",
                    (tenant_id, ver_id),
                ).fetchone()
                if not cert_row:
                    return 403, self._error("AF-UNCERTIFIED", "Uncertified Deployment Refused", 403, f"Agent version {ver_id} has not passed mandatory certification", req_id), res_headers
                rel_row = conn.execute(
                    "SELECT id FROM af_release WHERE tenant_id = ? AND agent_version_id = ? AND decision = 'APPROVED'",
                    (tenant_id, ver_id),
                ).fetchone()
                if not rel_row:
                    return 403, self._error("AF-UNAPPROVED", "Unapproved Deployment Refused", 403, f"Agent version {ver_id} does not have an APPROVED release", req_id), res_headers
                conn.execute("UPDATE af_agent_version SET status = 'PUBLISHED' WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id))
                conn.execute("UPDATE af_agent SET active_version_id = ?, lifecycle = 'ACTIVE', updated_at = ? WHERE tenant_id = ? AND id = ?", (ver_id, time.time(), tenant_id, agt_id))
                conn.commit()
            instance_id = self.runtime.deploy_agent(
                tenant_id=tenant_id,
                agent_id=agt_id,
                agent_version_id=ver_id,
                channel=channel,
                traffic_percent=traffic_percent,
            )
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="deployment",
                subject_id=instance_id,
                event_type="agent.deployed",
                actor=principal.principal_id,
                payload_hashes={"agent_id": agt_id, "version_id": ver_id, "channel": channel},
                timestamp=time.time(),
                tenant_id=tenant_id,
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 201, {
                "instance_id": instance_id,
                "agent_id": agt_id,
                "agent_version_id": ver_id,
                "status": "RUNNING",
                "evidence_id": ev_id,
            }, res_headers

        # ----------------- ROUTE 25C: POST /agents/{id}/execute -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/execute"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/execute", "")
            task = (body.get("task") or body.get("prompt") or "").strip()
            if not task:
                return 400, self._error("AF-VALIDATION", "Missing Task", 400, "task or prompt is required", req_id), res_headers
            if self.killswitch.is_killed("TENANT", tenant_id, tenant_id) or self.killswitch.is_killed("AGENT", agt_id, tenant_id):
                return 423, self._error("AF-KILLED", "Execution Halted", 423, "KillSwitch active", req_id), res_headers
            with self._get_connection() as conn:
                a_row = conn.execute(
                    "SELECT id, lifecycle, active_version_id FROM af_agent WHERE tenant_id = ? AND id = ?",
                    (tenant_id, agt_id),
                ).fetchone()
                if not a_row:
                    return 404, self._error("AF-NOT-FOUND", "Agent Not Found", 404, f"Agent {agt_id} not found", req_id), res_headers
                if a_row[1] in ("SUSPENDED", "RETIRED"):
                    return 403, self._error("AF-INACTIVE", "Agent Not Active", 403, f"Agent lifecycle is {a_row[1]}", req_id), res_headers
                ver_id = body.get("agent_version_id") or a_row[2]
                if not ver_id:
                    return 403, self._error("AF-UNPUBLISHED", "No Active Version", 403, "Agent has no published active version", req_id), res_headers
                inst_row = conn.execute(
                    "SELECT id FROM af_runtime_instance WHERE tenant_id = ? AND agent_id = ? AND agent_version_id = ? AND status = 'RUNNING'",
                    (tenant_id, agt_id, ver_id),
                ).fetchone()
                if not inst_row:
                    return 403, self._error("AF-NOT-DEPLOYED", "Agent Version Not Running", 403, f"Version {ver_id} has no RUNNING deployment", req_id), res_headers
                cert_row = conn.execute(
                    "SELECT id FROM af_certification WHERE tenant_id = ? AND agent_version_id = ? AND all_mandatory_passed = 1",
                    (tenant_id, ver_id),
                ).fetchone()
                if not cert_row:
                    return 403, self._error("AF-UNCERTIFIED", "Agent Version Not Certified", 403, f"Version {ver_id} is not certified", req_id), res_headers
                spec_row = conn.execute("SELECT spec FROM af_agent_version WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id)).fetchone()
                raw_spec = json.loads(spec_row[0]) if spec_row and spec_row[0] else {}

            try:
                safe_task = self.dlp.scan_input(task, tenant_id=tenant_id)
            except PermissionError as dlp_err:
                return 403, self._error("AF-DLP-BLOCKED", "Execution Blocked by DLP Firewall", 403, str(dlp_err), req_id), res_headers
            if hasattr(self.runtime, "execute_task"):
                exec_res = self.runtime.execute_task(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    agent_id=agt_id,
                    agent_version_id=ver_id,
                    task=safe_task,
                    principal_id=principal.principal_id,
                    spec=raw_spec,
                    correlation_id=req_id,
                )
            else:
                exec_res = {"agent_id": agt_id, "agent_version_id": ver_id, "state": "COMPLETED", "output": {"task": safe_task}}
            try:
                if "output" in exec_res:
                    exec_res["output"] = self.dlp.scan_output(exec_res["output"], tenant_id=tenant_id)
            except PermissionError as dlp_err:
                return 403, self._error("AF-DLP-BLOCKED", "Output Blocked by DLP Firewall", 403, str(dlp_err), req_id), res_headers
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="agent_execution",
                subject_id=exec_res.get("run_id") or agt_id,
                event_type="agent.task.executed",
                actor=principal.principal_id,
                payload_hashes={"task_sha256": hashlib.sha256(str(safe_task).encode()).hexdigest()},
                timestamp=time.time(),
                tenant_id=tenant_id,
            ))
            exec_res["evidence_id"] = ev_id
            res_headers["X-Evidence-Id"] = ev_id
            return 200, exec_res, res_headers

        # ----------------- ROUTE 25: POST /releases/{id}/publish -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/releases/") and path.endswith("/publish"):
            rel_id = path.replace("/api/v8/agent-factory/releases/", "").replace("/publish", "")
            with self._get_connection() as conn:
                cur = conn.execute("SELECT id, subject_kind, agent_version_id, batch_id, decision FROM af_release WHERE tenant_id = ? AND id = ?", (tenant_id, rel_id))
                r_row = cur.fetchone()
                if not r_row:
                    return 404, self._error("AF-NOT-FOUND", "Release Not Found", 404, f"Release {rel_id} not found", req_id), res_headers
                if r_row[4] != "APPROVED":
                    return 400, self._error("AF-APPROVAL-REQUIRED", "Release Not Approved", 400, "Release must be APPROVED before publishing", req_id), res_headers

            try:
                if r_row[1] == "team":
                    pub_res = self.release_manager.publish_atomic_team(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        release_id=rel_id,
                        batch_id=r_row[3],
                        published_by=principal.principal_id
                    )
                else:
                    ver_id = r_row[2]
                    now = time.time()
                    with self._get_connection() as conn:
                        conn.execute("UPDATE af_agent_version SET status = 'PUBLISHED' WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id))
                        conn.execute("UPDATE af_release SET decision = 'APPROVED' WHERE tenant_id = ? AND id = ?", (tenant_id, rel_id))
                        # Update agent lifecycle to ACTIVE and active_version_id
                        cur_v = conn.execute("SELECT agent_id FROM af_agent_version WHERE tenant_id = ? AND id = ?", (tenant_id, ver_id))
                        agt_id = cur_v.fetchone()[0]
                        conn.execute("UPDATE af_agent SET active_version_id = ?, lifecycle = 'ACTIVE', updated_at = ? WHERE tenant_id = ? AND id = ?", (ver_id, now, tenant_id, agt_id))
                        conn.commit()

                    ev_id = self.evidence.append_event(EvidenceEvent(
                        subject_kind="release",
                        subject_id=rel_id,
                        event_type="agent.published",
                        actor=principal.principal_id,
                        payload_hashes={"version_id": ver_id},
                        timestamp=now,
                        tenant_id=tenant_id
                    ))
                    pub_res = {"release_id": rel_id, "status": "PUBLISHED", "evidence_id": ev_id}

                res_headers["X-Evidence-Id"] = pub_res["evidence_id"]
                return 200, pub_res, res_headers
            except AtomicPublishFailedError as e:
                return 422, self._error("AF-PUBLISH-FAILED", "Atomic Publish Failed", 422, str(e), req_id), res_headers
            except Exception as e:
                return 500, self._error("AF-INTERNAL", "Publish Error", 500, str(e), req_id), res_headers

        # ----------------- ROUTE 26: GET /agents, GET /agents/{id}, /versions -----------------
        if method == "GET" and path == "/api/v8/agent-factory/agents":
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT id, slug, display_name, role_title, category, lifecycle, active_version_id, created_at FROM af_agent WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,)
                )
                agents = [
                    {"id": r[0], "slug": r[1], "display_name": r[2], "role_title": r[3], "category": r[4], "lifecycle": r[5], "active_version_id": r[6], "created_at": r[7]}
                    for r in cur.fetchall()
                ]
            return 200, {"items": agents}, res_headers

        if method == "GET" and path.startswith("/api/v8/agent-factory/agents/") and not path.endswith("/assignments") and not path.endswith("/rollback") and not path.endswith("/monitoring"):
            parts = path.replace("/api/v8/agent-factory/agents/", "").split("/")
            agt_id = parts[0]
            with self._get_connection() as conn:
                if len(parts) == 1:
                    cur = conn.execute(
                        "SELECT id, slug, display_name, role_title, category, lifecycle, active_version_id, created_at FROM af_agent WHERE tenant_id = ? AND id = ?",
                        (tenant_id, agt_id)
                    )
                    r = cur.fetchone()
                    if not r:
                        return 404, self._error("AF-NOT-FOUND", "Agent Not Found", 404, f"Agent {agt_id} not found", req_id), res_headers
                    return 200, {"id": r[0], "slug": r[1], "display_name": r[2], "role_title": r[3], "category": r[4], "lifecycle": r[5], "active_version_id": r[6], "created_at": r[7]}, res_headers
                elif len(parts) == 2 and parts[1] == "versions":
                    cur = conn.execute(
                        "SELECT id, semver, status, risk_tier, created_at FROM af_agent_version WHERE tenant_id = ? AND agent_id = ? ORDER BY created_at DESC",
                        (tenant_id, agt_id)
                    )
                    versions = [
                        {"version_id": r[0], "semver": r[1], "status": r[2], "risk_tier": r[3], "created_at": r[4]}
                        for r in cur.fetchall()
                    ]
                    return 200, {"agent_id": agt_id, "versions": versions}, res_headers

        # ----------------- ROUTE 28: POST /agents/{id}/assignments -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/assignments"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/assignments", "")
            ver_id = body.get("agent_version_id")
            assignee_kind = body.get("assignee_kind", "department")
            assignee_id = body.get("assignee_id")
            if not ver_id or not assignee_id:
                return 400, self._error("AF-VALIDATION", "Missing Parameters", 400, "agent_version_id and assignee_id required", req_id), res_headers

            try:
                asgn_res = self.provisioner.assign(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    agent_id=agt_id,
                    agent_version_id=ver_id,
                    assignee_kind=assignee_kind,
                    assignee_id=assignee_id,
                    assigned_by=principal.principal_id
                )
                res_headers["X-Evidence-Id"] = asgn_res["evidence_id"]
                return 200, asgn_res, res_headers
            except Exception as e:
                return 400, self._error("AF-PROVISION-ERROR", "Assignment Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 29: DELETE /assignments/{id} -----------------
        if method == "DELETE" and path.startswith("/api/v8/agent-factory/assignments/"):
            asgn_id = path.split("/")[-1]
            try:
                rev_res = self.provisioner.revoke(tenant_id=tenant_id, assignment_id=asgn_id, revoked_by=principal.principal_id)
                res_headers["X-Evidence-Id"] = rev_res["evidence_id"]
                return 200, rev_res, res_headers
            except Exception as e:
                return 400, self._error("AF-PROVISION-ERROR", "Revocation Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 32: POST /agents/{id}/rollback -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/rollback"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/rollback", "")
            target_ver_id = body.get("to_version") or body.get("target_version_id")
            reason = body.get("reason", "Operator rollback")
            if not target_ver_id:
                return 400, self._error("AF-VALIDATION", "Missing Target Version", 400, "to_version is required for rollback", req_id), res_headers

            try:
                rb_res = self.release_manager.rollback_to_version(
                    tenant_id=tenant_id,
                    agent_id=agt_id,
                    target_version_id=target_ver_id,
                    reason=reason,
                    initiated_by=principal.principal_id
                )
                res_headers["X-Evidence-Id"] = rb_res["evidence_id"]
                return 200, rb_res, res_headers
            except Exception as e:
                return 400, self._error("AF-ROLLBACK-ERROR", "Rollback Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 30: GET /agents/{id}/monitoring -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/monitoring"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/monitoring", "")
            try:
                mon_res = self.monitoring.get_monitoring_summary(tenant_id=tenant_id, agent_id=agt_id)
                return 200, mon_res, res_headers
            except Exception as e:
                return 404, self._error("AF-NOT-FOUND", "Monitoring Not Found", 404, str(e), req_id), res_headers

        # ----------------- ROUTE 31: POST /agents/{id}/upgrades (Upgrade lane, AT-03) -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/upgrades"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/upgrades", "")
            new_semver = body.get("new_semver", "1.1.0")
            spec_delta = body.get("spec_delta") or body.get("delta") or {}
            simulate_regression = body.get("simulate_regression", False)

            try:
                upg_res = self.lifecycle.upgrade_agent(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    agent_id=agt_id,
                    new_semver=new_semver,
                    spec_delta=spec_delta,
                    initiated_by=principal.principal_id,
                    simulate_regression=simulate_regression
                )
                res_headers["X-Evidence-Id"] = upg_res["evidence_id"]
                return 201, upg_res, res_headers
            except UpgradeRegressionError as e:
                return 422, self._error("AF-G10-REGRESSION", "Upgrade Regression Detected", 422, str(e), req_id), res_headers
            except Exception as e:
                return 400, self._error("AF-UPGRADE-ERROR", "Upgrade Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 33: POST /agents/{id}/suspend (AT-18) -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/suspend"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/suspend", "")
            reason = body.get("reason", "Operator suspend")
            try:
                susp_res = self.lifecycle.suspend_agent(
                    tenant_id=tenant_id,
                    agent_id=agt_id,
                    reason=reason,
                    initiated_by=principal.principal_id
                )
                res_headers["X-Evidence-Id"] = susp_res["evidence_id"]
                return 200, susp_res, res_headers
            except Exception as e:
                return 400, self._error("AF-LIFECYCLE-ERROR", "Suspend Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 34: POST /agents/{id}/resume -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/resume"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/resume", "")
            try:
                res_res = self.lifecycle.resume_agent(
                    tenant_id=tenant_id,
                    agent_id=agt_id,
                    initiated_by=principal.principal_id
                )
                res_headers["X-Evidence-Id"] = res_res["evidence_id"]
                return 200, res_res, res_headers
            except Exception as e:
                return 400, self._error("AF-LIFECYCLE-ERROR", "Resume Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 35: POST /agents/{id}/retire -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/retire"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/retire", "")
            reason = body.get("reason", "Decommissioned")
            try:
                ret_res = self.lifecycle.retire_agent(
                    tenant_id=tenant_id,
                    agent_id=agt_id,
                    reason=reason,
                    initiated_by=principal.principal_id
                )
                res_headers["X-Evidence-Id"] = ret_res["evidence_id"]
                return 200, ret_res, res_headers
            except Exception as e:
                return 400, self._error("AF-LIFECYCLE-ERROR", "Retire Failed", 400, str(e), req_id), res_headers

        # ----------------- FEEDBACK ROUTE: POST /agents/{id}/feedback -----------------
        if method == "POST" and path.startswith("/api/v8/agent-factory/agents/") and path.endswith("/feedback"):
            agt_id = path.replace("/api/v8/agent-factory/agents/", "").replace("/feedback", "")
            ver_id = body.get("agent_version_id")
            rating = body.get("rating", 5)
            category = body.get("category", "quality")
            comment = body.get("comment", "")
            task_ref = body.get("task_ref")
            try:
                fb_res = self.monitoring.record_feedback(
                    tenant_id=tenant_id,
                    agent_id=agt_id,
                    agent_version_id=ver_id,
                    from_principal=principal.principal_id,
                    rating=rating,
                    category=category,
                    comment=comment,
                    task_ref=task_ref
                )
                res_headers["X-Evidence-Id"] = fb_res["evidence_id"]
                return 201, fb_res, res_headers
            except Exception as e:
                return 400, self._error("AF-FEEDBACK-ERROR", "Feedback Recording Failed", 400, str(e), req_id), res_headers

        # ----------------- ROUTE 36: POST /kill -----------------
        if method == "POST" and path == "/api/v8/agent-factory/kill":
            denied = _require_human_approver()
            if denied:
                return denied
            scope = body.get("scope", "AGENT").upper()
            target_id = body.get("target_id")
            reason = body.get("reason", "Administrative emergency halt")
            if not target_id:
                return 400, self._error("AF-VALIDATION", "Missing target_id", 400, "target_id required for kill switch", req_id), res_headers

            try:
                from core.distributed_coordination import coordination
                from core.killswitch_matrix import KillSwitchMatrix
                coordination.set_killswitch_state(scope, target_id, True, reason)
                ks = KillSwitchMatrix(tenant_id=tenant_id)
                ks.activate(scope, target_id, reason=reason, activated_by=principal.principal_id)
            except Exception as e:
                return 500, self._error("AF-INTERNAL", "KillSwitch Failure", 500, str(e), req_id), res_headers

            # Evidence append
            ev_id = self.evidence.append_event(EvidenceEvent(
                subject_kind="kill_switch",
                subject_id=target_id,
                event_type="kill_switch.activated",
                actor=principal.principal_id,
                payload_hashes={"scope": scope, "target_id": target_id, "reason": reason},
                timestamp=time.time(),
                tenant_id=tenant_id
            ))
            res_headers["X-Evidence-Id"] = ev_id
            return 200, {
                "killed": True,
                "scope": scope,
                "target_id": target_id,
                "reason": reason,
                "evidence_id": ev_id
            }, res_headers

        # ----------------- ROUTE 37: GET /quotas -----------------
        if method == "GET" and path == "/api/v8/agent-factory/quotas":
            period = time.strftime("%Y-%m")
            with self._get_connection() as conn:
                cur = conn.execute(
                    "SELECT metric, used, limit_value FROM af_quota_usage WHERE tenant_id = ? AND period = ?",
                    (tenant_id, period)
                )
                quotas = {r[0]: {"used": r[1], "limit": r[2]} for r in cur.fetchall()}
                if not quotas:
                    quotas = {
                        "builds": {"used": 0, "limit": 10},
                        "agents_published": {"used": 0, "limit": 50},
                        "cost_usd": {"used": 0.0, "limit": 25.0}
                    }
            return 200, {"tenant_id": tenant_id, "period": period, "quotas": quotas}, res_headers

        # ----------------- ROUTE 38: GET /evidence/{id} -----------------
        if method == "GET" and path.startswith("/api/v8/agent-factory/evidence/"):
            ev_query_id = path.split("/")[-1]
            try:
                ledger = self.evidence._get_ledger()
                record = ledger.get_evidence(ev_query_id)
                rec_tenant = (record.get("metadata") or {}).get("tenant_id") if isinstance(record, dict) else None
                if not record or rec_tenant != tenant_id:
                    return 404, self._error("AF-NOT-FOUND", "Evidence Not Found", 404, f"Evidence {ev_query_id} not found", req_id), res_headers
                return 200, record, res_headers
            except Exception as e:
                return 500, self._error("AF-INTERNAL", "Evidence Retrieval Error", 500, str(e), req_id), res_headers

        return 404, self._error("AF-NOT-FOUND", "Endpoint Not Found", 404, f"Route {method} {path} not found", req_id), res_headers
