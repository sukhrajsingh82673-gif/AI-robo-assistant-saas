"""HTTP router for Prompt 05 — /api/org/* and /api/ceo/missions/delegate."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.auth import AuthorizationEnforcer
from core.org_builder.archetypes import list_archetypes
from core.org_builder.builder import OrgBuilderService
from core.org_builder.capability_gap import (
    approve_capability_gap,
    list_capability_gaps,
    report_capability_gap,
    resolve_capability_gap,
)
from core.org_builder.evolution import evolve_organisation, list_evolution_events
from core.org_builder.training import (
    evaluate_agent_training,
    list_training,
    submit_human_course,
)
from core.org_builder.workflows import (
    WorkflowGovernanceError,
    advance_corporate_workflow,
    list_workflow_runs,
    start_corporate_workflow,
)

WriteResult = Optional[Tuple[Dict[str, Any], int]]


def _one(query_params: Dict[str, List[str]], key: str) -> Optional[str]:
    vals = (query_params or {}).get(key)
    return vals[0] if vals else None


def _role(ctx: Dict[str, Any]) -> str:
    return str((ctx or {}).get("role") or "")


def _actor(ctx: Dict[str, Any]) -> str:
    return str((ctx or {}).get("user_id") or "system")


def handle_get(
    path: str,
    query_params: Dict[str, List[str]],
    tenant_id: str,
    company_id: str,
    auth_context: Dict[str, Any],
) -> WriteResult:
    if not path.startswith("/api/org"):
        return None
    if not AuthorizationEnforcer.can_view_reports(_role(auth_context)):
        return ({"success": False, "error": "INSUFFICIENT_PERMISSIONS"}, 403)
    cid = _one(query_params, "company_id") or company_id
    try:
        if path == "/api/org/archetypes":
            items = list_archetypes()
            return ({"success": True, "archetypes": items, "count": len(items)}, 200)

        svc = OrgBuilderService(tenant_id, cid)
        if path in ("/api/org", "/api/org/overview"):
            return (svc.get_overview(), 200)

        if path == "/api/org/roles":
            roles = svc.list_roles()
            return ({"success": True, "roles": roles, "count": len(roles)}, 200)

        if path == "/api/org/regulatory":
            ov = svc.get_overview()
            regs = ov.get("regulatory_checklist") or []
            return ({"success": True, "regulatory_checklist": regs, "count": len(regs)}, 200)

        if path == "/api/org/workflows":
            wfs = list_workflow_runs(tenant_id, cid)
            return ({"success": True, "workflows": wfs, "count": len(wfs)}, 200)

        if path == "/api/org/capability-gaps":
            gaps = list_capability_gaps(tenant_id, cid)
            return ({"success": True, "gaps": gaps, "count": len(gaps)}, 200)

        if path == "/api/org/training":
            return ({"success": True, **list_training(tenant_id, cid)}, 200)

        if path == "/api/org/evolution":
            events = list_evolution_events(tenant_id, cid)
            return ({"success": True, "events": events, "count": len(events)}, 200)

        return None
    except Exception as exc:
        return ({"success": False, "error": str(exc)}, 500)


def handle_post(
    path: str,
    req_data: Dict[str, Any],
    tenant_id: str,
    company_id: str,
    auth_context: Dict[str, Any],
) -> WriteResult:
    if not (path.startswith("/api/org") or path == "/api/ceo/missions/delegate"):
        return None
    req_data = req_data or {}
    cid = str(req_data.get("company_id") or company_id)
    role = _role(auth_context)
    actor = _actor(auth_context)

    if not AuthorizationEnforcer.can_approve(role):
        return ({"success": False, "error": "INSUFFICIENT_PERMISSIONS: Owner or Executive role required."}, 403)

    try:
        svc = OrgBuilderService(tenant_id, cid)

        if path == "/api/org/build":
            res = svc.build_for_company(
                tailor_with_ai=bool(req_data.get("tailor_with_ai", True)),
                force_rebuild=bool(req_data.get("force_rebuild", False)),
                actor_id=actor,
                trigger="api_build",
            )
            return (res, 200)

        if path == "/api/org/evolve":
            res = evolve_organisation(
                tenant_id,
                cid,
                trigger=str(req_data.get("trigger") or "manual_evolution"),
                actor_id=actor,
                style_updates=req_data.get("style_updates"),
                added_skills=req_data.get("added_skills"),
                added_tools=req_data.get("added_tools"),
                refresh_regulatory=bool(req_data.get("refresh_regulatory", False)),
                country=str(req_data.get("country") or ""),
            )
            return (res, 200)

        if path == "/api/ceo/missions/delegate":
            res = svc.delegate_mission(
                title=str(req_data.get("title") or "Executive Mission"),
                objective=str(req_data.get("objective") or ""),
                actor_id=actor,
                auto_execute_safe_steps=bool(req_data.get("auto_execute_safe_steps", True)),
            )
            return (res, 201)

        if path.startswith("/api/org/managers/") and path.endswith("/evaluate-reports"):
            mgr_id = path.split("/")[4]
            res = svc.evaluate_direct_reports(
                mgr_id,
                period_start=float(req_data.get("period_start") or 0.0),
                period_end=float(req_data["period_end"]) if req_data.get("period_end") is not None else None,
            )
            return (res, 200)

        if path.startswith("/api/org/workflows/") and path.endswith("/start"):
            wf_code = path.split("/")[4]
            try:
                res = start_corporate_workflow(
                    tenant_id,
                    cid,
                    wf_code,
                    owner_employee_id=str(req_data.get("owner_employee_id") or ""),
                    auditor_employee_id=str(req_data.get("auditor_employee_id") or ""),
                    audited_owner_employee_id=str(req_data.get("audited_owner_employee_id") or ""),
                    actor_id=actor,
                )
                return ({"success": True, **res}, 201)
            except WorkflowGovernanceError as exc:
                return ({"success": False, "error": str(exc)}, 409)

        if path.startswith("/api/org/workflows/runs/") and path.endswith("/advance"):
            run_id = path.split("/")[5]
            try:
                res = advance_corporate_workflow(
                    tenant_id,
                    cid,
                    run_id,
                    actor_id=actor,
                    owner_approved=bool(req_data.get("owner_approved", False)),
                    note=str(req_data.get("note") or ""),
                )
                return ({"success": True, **res}, 200)
            except WorkflowGovernanceError as exc:
                return ({"success": False, "error": str(exc)}, 409)

        if path == "/api/org/capability-gaps":
            res = report_capability_gap(
                tenant_id,
                cid,
                reporter_employee_id=str(req_data.get("reporter_employee_id") or ""),
                requested_capability=str(req_data.get("requested_capability") or ""),
                task_context=str(req_data.get("task_context") or ""),
                candidate_source=str(req_data.get("candidate_source") or ""),
                license_spdx=str(req_data.get("license_spdx") or ""),
                version=str(req_data.get("version") or "0.1.0"),
            )
            return ({"success": True, **res}, 201)

        if path.startswith("/api/org/capability-gaps/") and path.endswith("/resolve"):
            gap_id = path.split("/")[4]
            res = resolve_capability_gap(tenant_id, cid, gap_id)
            code = 422 if res.get("status") == "REFUSED_UNLICENSED" else 200
            return ({"success": res.get("status") != "REFUSED_UNLICENSED", **res}, code)

        if path.startswith("/api/org/capability-gaps/") and path.endswith("/approve"):
            gap_id = path.split("/")[4]
            try:
                res = approve_capability_gap(
                    tenant_id,
                    cid,
                    gap_id,
                    decision=str(req_data.get("decision") or ""),
                    approver_role=role,
                    actor_id=actor,
                )
                return ({"success": True, **res}, 200)
            except PermissionError as exc:
                return ({"success": False, "error": str(exc)}, 403)

        if path == "/api/org/training/evaluate":
            res = evaluate_agent_training(
                tenant_id,
                cid,
                programme_id=str(req_data.get("programme_id") or ""),
                subject_id=str(req_data.get("subject_id") or ""),
                score=float(req_data.get("score") or 0.0),
                actor_id=actor,
            )
            return ({"success": True, **res}, 200)

        if path == "/api/org/training/human-course/submit":
            res = submit_human_course(
                tenant_id,
                cid,
                programme_id=str(req_data.get("programme_id") or ""),
                user_id=actor,
                answers=list(req_data.get("answers") or []),
            )
            return ({"success": True, **res}, 200)

        return None
    except ValueError as exc:
        return ({"success": False, "error": str(exc)}, 400)
    except Exception as exc:
        return ({"success": False, "error": str(exc)}, 500)
