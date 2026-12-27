"""Governed GitHub PR-only client for the Co-worker (W2).

Security invariants:
  - Reads fine-grained token ONLY from SettingsSecretVault (never printed/returned).
  - Refuses pushes to main/master/production, force-pushes, PR merges, and
    branch-protection changes.
  - Refuses repositories outside ``coworker_github_allowed_repos`` when configured.
  - Honestly returns ``NOT_CONFIGURED`` when no token is stored.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from core.coworker.node_policy import evaluate_node_task_policy, redact_value


class GitHubPolicyError(PermissionError):
    """Raised when a requested GitHub operation violates PR-only policy."""


def _resolve_github_token(tenant_id: str, company_id: str) -> str:
    try:
        from core.db import db, tenant_scope
        from core.settings.service import settings_v2_service
        from core.settings.secrets import settings_vault
        from core.settings.models import ScopeType
        ref = str(
            settings_v2_service.resolve_runtime_value(
                "coworker_github_token_ref",
                tenant_id=tenant_id,
                company_id=company_id,
                default="coworker_github_token",
            )
            or "coworker_github_token"
        ).strip()
        with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
            tok = settings_vault.decrypt_for_runtime(
                conn, tenant_id, ScopeType.COMPANY, company_id, ref
            )
        return str(tok or "").strip()
    except Exception:
        return ""


def _assert_github_write_allowed(
    *,
    tenant_id: str,
    company_id: str,
    principal_id: str,
    principal_type: str,
    target: str,
    intent: str,
    mission_id: str,
    parameters: Dict[str, Any],
    approval_id: Optional[str],
    grant_id: Optional[str],
) -> None:
    import time as _time
    import uuid as _uuid
    from core.action_envelope import ActionEnvelope
    from core.action_gateway import ActionGatewayRejection, action_gateway

    now = _time.time()
    env = ActionEnvelope(
        action_id=f"act_gh_{_uuid.uuid4().hex[:10]}",
        tenant_id=tenant_id,
        company_id=company_id,
        mission_id=mission_id,
        workflow_id="coworker_github",
        agent_id=principal_id,
        parent_agent_id=None,
        capability_id="",
        target=target,
        intent=intent,
        parameters_hash="",
        risk_class="HIGH",
        authorization_contract_id=grant_id,
        approval_id=approval_id,
        credential_handle=None,
        idempotency_key=f"gh-{_uuid.uuid4().hex[:20]}",
        deadline=now + 60.0,
        parent_action_id=None,
        causality_id="github_write",
        created_at=now,
        expires_at=now + 60.0,
        parameters=dict(parameters),
        action_class="EXTERNAL_API_WRITE",
        principal_type=principal_type,
        principal_id=principal_id,
    )
    decision = action_gateway.evaluate_decision_gate(env)
    if not decision.allowed:
        raise ActionGatewayRejection(decision.step_number, decision.rule_id, decision.reason)


def _gh_request(
    method: str,
    path: str,
    token: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    tenant_id: str,
    company_id: Optional[str] = None,
    principal_id: str = "agt_github",
    principal_type: str = "AGENT",
    approval_id: Optional[str] = None,
    grant_id: Optional[str] = None,
    gate_target: Optional[str] = None,
    approval_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not tenant_id or tenant_id == "default":
        raise ValueError("tenant_id is mandatory for GitHub requests (no default tenant allowed)")
    if method.upper() != "GET":
        if not company_id:
            raise ValueError("company_id is mandatory for mutating GitHub requests")
        clean_params = dict(approval_payload) if approval_payload is not None else dict(payload or {})
        _assert_github_write_allowed(
            tenant_id=tenant_id,
            company_id=company_id,
            principal_id=principal_id,
            principal_type=principal_type,
            target=gate_target or f"github:{path}",
            intent=f"GitHub {method.upper()} {path}",
            mission_id=f"github:{method.upper()}:{path}",
            parameters=clean_params,
            approval_id=approval_id,
            grant_id=grant_id,
        )
    else:
        from core.killswitch_matrix import KillSwitchMatrix
        KillSwitchMatrix(tenant_id=tenant_id).assert_can_execute(
            company_id=company_id,
            integration_id="github",
            external_communication=False,
        )
    url = f"https://api.github.com{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "zonata-coworker",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def create_branch_commit_and_pr(
    *,
    tenant_id: str,
    company_id: str,
    repo: str,
    branch: str,
    title: str,
    body: str,
    files: Optional[List[Dict[str, str]]] = None,
    base_branch: str = "main",
    principal_id: str = "agt_github",
    principal_type: str = "AGENT",
    approval_id: Optional[str] = None,
    grant_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a non-protected branch, commit files, and open a PR (never merges)."""
    verdict = evaluate_node_task_policy(
        tenant_id=tenant_id,
        company_id=company_id,
        capability="github",
        action_type="github.push",
        payload={"repo": repo, "branch": branch, "base_branch": base_branch},
    )
    if not verdict.allowed:
        raise GitHubPolicyError(f"{verdict.code}: {verdict.reason}")

    token = _resolve_github_token(tenant_id, company_id)
    if not token:
        return {
            "success": False,
            "status": "NOT_CONFIGURED",
            "code": "GITHUB_TOKEN_NOT_CONFIGURED",
            "message": "No fine-grained GitHub token configured in Settings secret store.",
        }

    safe_branch = str(redact_value(branch, [token]))
    safe_title = str(redact_value(title, [token]))
    safe_body = str(redact_value(body, [token]))
    import hashlib as _hashlib
    sanitized_files = []
    for fobj in files or []:
        fpath = str(fobj.get("path") or "").lstrip("/")
        safe_content = str(redact_value(str(fobj.get("content") or ""), [token]))
        sanitized_files.append((fpath, safe_content))
    pr_target = f"github:pr:{repo}:{safe_branch}"
    pr_approval_payload = {
        "repo": repo,
        "branch": safe_branch,
        "base_branch": base_branch,
        "title": safe_title,
        "body": safe_body,
        "files": [
            {"path": fp, "sha256": _hashlib.sha256(fc.encode("utf-8")).hexdigest()}
            for fp, fc in sanitized_files
        ],
    }
    try:
        from core.action_gateway import ActionGatewayRejection
        # Pre-flight governance gate before making even a read call to GitHub
        _assert_github_write_allowed(
            tenant_id=tenant_id,
            company_id=company_id,
            principal_id=principal_id,
            principal_type=principal_type,
            target=pr_target,
            intent=f"GitHub PR {repo}:{safe_branch}",
            mission_id=f"github:pr:{repo}:{safe_branch}",
            parameters=pr_approval_payload,
            approval_id=approval_id,
            grant_id=grant_id,
        )
        ref_data = _gh_request("GET", f"/repos/{repo}/git/ref/heads/{base_branch}", token, tenant_id=tenant_id, company_id=company_id)
        base_sha = ref_data["object"]["sha"]
        _gh_request(
            "POST", f"/repos/{repo}/git/refs", token,
            {"ref": f"refs/heads/{safe_branch}", "sha": base_sha},
            tenant_id=tenant_id, company_id=company_id,
            principal_id=principal_id, principal_type=principal_type,
            approval_id=approval_id, grant_id=grant_id,
            gate_target=pr_target, approval_payload=pr_approval_payload,
        )
        for fpath, safe_content in sanitized_files:
            content_b64 = base64.b64encode(safe_content.encode("utf-8")).decode("ascii")
            commit_msg = str(redact_value(f"chore(coworker): update {fpath}", [token]))
            _gh_request(
                "PUT", f"/repos/{repo}/contents/{fpath}", token,
                {"message": commit_msg, "content": content_b64, "branch": safe_branch},
                tenant_id=tenant_id, company_id=company_id,
                principal_id=principal_id, principal_type=principal_type,
                approval_id=approval_id, grant_id=grant_id,
                gate_target=pr_target, approval_payload=pr_approval_payload,
            )
        pr = _gh_request(
            "POST", f"/repos/{repo}/pulls", token,
            {"title": safe_title, "body": safe_body, "head": safe_branch, "base": base_branch},
            tenant_id=tenant_id, company_id=company_id,
            principal_id=principal_id, principal_type=principal_type,
            approval_id=approval_id, grant_id=grant_id,
            gate_target=pr_target, approval_payload=pr_approval_payload,
        )
        return {
            "success": True,
            "status": "PR_OPENED",
            "pr_number": pr.get("number"),
            "pr_url": pr.get("html_url"),
            "branch": safe_branch,
        }
    except ActionGatewayRejection:
        raise
    except urllib.error.HTTPError as exc:
        err = redact_value(exc.read().decode("utf-8", errors="replace")[:200], [token])
        return {"success": False, "status": "ERROR", "code": f"GITHUB_HTTP_{exc.code}", "message": err}
    except Exception as exc:
        return {"success": False, "status": "ERROR", "code": "GITHUB_ERROR", "message": redact_value(str(exc), [token])}
