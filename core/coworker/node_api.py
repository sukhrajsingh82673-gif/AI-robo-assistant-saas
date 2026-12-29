"""HTTP router for Prompt 06 — Co-worker Computer Nodes & Improvement Loop."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from core.coworker.computer_node import (
    NodeAuthError,
    build_node_package_tarball,
    create_pairing_code,
    get_capabilities_status,
    list_nodes,
    list_screenshots,
    list_tasks,
    pair_node,
    poll_tasks,
    record_heartbeat,
    revoke_node,
    submit_task,
    submit_task_result,
    verify_node_request,
)
from core.coworker.github_pr import GitHubPolicyError, create_branch_commit_and_pr
from core.coworker.improvement_loop import list_proposals, run_improvement_loop
from core.db import db

RouteResult = Optional[Tuple[Any, int, Optional[str]]]


def _resolve_verified_company_id(
    tenant_id: str,
    supplied_company_id: Optional[str],
    default_company_id: Optional[str],
) -> Optional[str]:
    tid = str(tenant_id or "").strip()
    if not tid:
        return None
    target = str(supplied_company_id or "").strip() or str(default_company_id or "").strip()
    with db.get_connection() as conn:
        if target:
            row = conn.execute(
                "SELECT company_id FROM companies WHERE company_id = ? AND tenant_id = ?",
                (target, tid),
            ).fetchone()
            return str(row[0]) if row else None
        row = conn.execute(
            "SELECT company_id FROM companies WHERE tenant_id = ? ORDER BY created_at ASC LIMIT 1",
            (tid,),
        ).fetchone()
        return str(row[0]) if row else None


def _not_found_company() -> Tuple[Dict[str, Any], int]:
    return ({"success": False, "code": "COMPANY_NOT_FOUND", "error": "Company not found in this tenant."}, 404)


def handle_node_public_post(
    path: str,
    headers: Dict[str, str],
    raw_body: bytes,
    *,
    client_ip: str = "unknown",
) -> Optional[Tuple[Dict[str, Any], int]]:
    """Public routes authenticated strictly by pairing code or Ed25519 node signature."""
    if path == "/api/coworker/nodes/pair":
        try:
            body = json.loads((raw_body or b"{}").decode("utf-8") or "{}")
            res = pair_node(
                pairing_code=str(body.get("pairing_code") or ""),
                public_key=str(body.get("public_key") or ""),
                label=str(body.get("label") or ""),
                platform=str(body.get("platform") or "linux"),
                node_version=str(body.get("node_version") or "0.1.0"),
                workspace_path=str(body.get("workspace_path") or ""),
                client_key=client_ip,
            )
            return ({"success": True, **res}, 201)
        except NodeAuthError as exc:
            code_txt = str(exc).split(":")[0]
            status = 429 if code_txt == "PAIRING_LOCKED_OUT" else 401
            return ({"success": False, "code": code_txt, "error": str(exc)}, status)
        except Exception as exc:
            return ({"success": False, "error": str(exc)}, 400)

    if path in ("/api/coworker/nodes/heartbeat", "/api/coworker/nodes/poll") or (
        path.startswith("/api/coworker/nodes/tasks/") and path.endswith("/result")
    ):
        try:
            node = verify_node_request(headers, raw_body)
            body = json.loads((raw_body or b"{}").decode("utf-8") or "{}")
        except NodeAuthError as exc:
            code_txt = str(exc).split(":")[0]
            status = 403 if code_txt in ("NODE_REVOKED", "REPLAY_NONCE_DETECTED") else 401
            return ({"success": False, "code": code_txt, "error": str(exc)}, status)
        except Exception as exc:
            return ({"success": False, "error": str(exc)}, 400)

        if path == "/api/coworker/nodes/heartbeat":
            return (record_heartbeat(node, body), 200)
        if path == "/api/coworker/nodes/poll":
            tasks = poll_tasks(node, max_items=int(body.get("max_items") or 5))
            return ({"success": True, "tasks": tasks, "count": len(tasks)}, 200)
        task_id = path.split("/")[5]
        res = submit_task_result(node, task_id, body)
        return (res, 200 if res.get("success") else 404)

    return None


def handle_user_get(
    path: str,
    tenant_id: str,
    company_id: str,
    query_params: Optional[Dict[str, List[str]]] = None,
) -> RouteResult:
    if path == "/api/coworker/nodes/package.tar.gz":
        return (build_node_package_tarball(), 200, "application/gzip")
    supplied = ((query_params or {}).get("company_id") or [None])[0]
    cid = _resolve_verified_company_id(tenant_id, supplied, company_id)
    if not cid:
        err, st = _not_found_company()
        return (err, st, "application/json")
    if path == "/api/coworker/capabilities":
        return (get_capabilities_status(tenant_id, cid), 200, "application/json")
    if path == "/api/coworker/nodes":
        caps = get_capabilities_status(tenant_id, cid)
        return ({"success": True, "nodes": list_nodes(tenant_id, cid), "node_connected": caps["node_connected"], "capabilities": caps["capabilities"]}, 200, "application/json")
    if path == "/api/coworker/nodes/tasks":
        items = list_tasks(tenant_id, cid)
        return ({"success": True, "tasks": items, "count": len(items)}, 200, "application/json")
    if path == "/api/coworker/nodes/screenshots":
        items = list_screenshots(tenant_id, cid)
        return ({"success": True, "screenshots": items, "count": len(items)}, 200, "application/json")
    if path == "/api/improvement/proposals":
        items = list_proposals(tenant_id, cid)
        return ({"success": True, "proposals": items, "count": len(items)}, 200, "application/json")
    return None


def handle_user_post(
    path: str,
    req_data: Dict[str, Any],
    tenant_id: str,
    company_id: str,
    auth_context: Dict[str, Any],
) -> Optional[Tuple[Dict[str, Any], int]]:
    actor = str((auth_context or {}).get("user_id") or "owner")
    role = str((auth_context or {}).get("role") or "").upper()
    req_data = req_data or {}

    supplied = req_data.get("company_id")
    cid = _resolve_verified_company_id(tenant_id, str(supplied) if supplied else None, company_id)
    if not cid:
        return _not_found_company()

    if path == "/api/coworker/nodes/pair-code":
        if role not in ("OWNER", "ADMIN", "EXECUTIVE"):
            return ({"success": False, "error": "OWNER_OR_ADMIN_REQUIRED"}, 403)
        res = create_pairing_code(
            tenant_id,
            cid,
            label=str(req_data.get("label") or ""),
            ttl_seconds=int(req_data.get("ttl_seconds") or 300),
            created_by=actor,
        )
        return ({"success": True, **res}, 201)

    if path.startswith("/api/coworker/nodes/") and path.endswith("/revoke"):
        if role not in ("OWNER", "ADMIN", "EXECUTIVE"):
            return ({"success": False, "error": "OWNER_OR_ADMIN_REQUIRED"}, 403)
        node_id = path.split("/")[4]
        res = revoke_node(tenant_id, cid, node_id, reason=str(req_data.get("reason") or "owner_kill_switch"), actor_id=actor)
        if not res:
            return ({"success": False, "code": "NODE_NOT_FOUND", "error": "Node not found in this company."}, 404)
        return ({"success": True, **res}, 200)

    if path == "/api/coworker/nodes/tasks":
        return submit_task(
            tenant_id,
            cid,
            capability=str(req_data.get("capability") or "terminal"),
            action_type=str(req_data.get("action_type") or "terminal.exec"),
            payload=req_data.get("payload") if isinstance(req_data.get("payload"), dict) else {},
            scope=str(req_data.get("scope") or "COMPANY").upper(),
            node_id=str(req_data.get("node_id") or ""),
            created_by=actor,
        )

    if path == "/api/coworker/nodes/github/pr":
        from core.action_gateway import ActionGatewayRejection
        ptype_raw = str((auth_context or {}).get("principal_type") or "").upper()
        if ptype_raw in ("AGENT", "AI_EMPLOYEE", "MODEL") or role in ("AGENT", "AI_EMPLOYEE", "MODEL"):
            gh_ptype = ptype_raw if ptype_raw in ("AGENT", "AI_EMPLOYEE", "MODEL") else role
        elif role == "OWNER":
            gh_ptype = "OWNER"
        else:
            gh_ptype = "HUMAN"
        try:
            res = create_branch_commit_and_pr(
                tenant_id=tenant_id,
                company_id=cid,
                repo=str(req_data.get("repo") or ""),
                branch=str(req_data.get("branch") or ""),
                title=str(req_data.get("title") or ""),
                body=str(req_data.get("body") or ""),
                files=list(req_data.get("files") or []),
                base_branch=str(req_data.get("base_branch") or "main"),
                principal_id=actor,
                principal_type=gh_ptype,
                approval_id=req_data.get("approval_id"),
                grant_id=req_data.get("grant_id"),
            )
            return (res, 201 if res.get("success") else (200 if res.get("status") == "NOT_CONFIGURED" else 422))
        except ActionGatewayRejection as exc:
            return ({"success": False, "code": f"GATEWAY_DENIED:{exc.rule}", "rule": exc.rule, "error": exc.message}, 403)
        except GitHubPolicyError as exc:
            return ({"success": False, "code": "GITHUB_POLICY_FORBIDDEN", "error": str(exc)}, 403)

    if path == "/api/improvement/run":
        res = run_improvement_loop(
            tenant_id,
            cid,
            signals=list(req_data.get("signals") or []),
            run_day=req_data.get("run_day"),
        )
        return (res, 200)

    return None
