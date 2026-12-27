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


def _gh_request(method: str, path: str, token: str, payload: Optional[Dict[str, Any]] = None, *, tenant_id: str = "tnt_primary", company_id: Optional[str] = None) -> Dict[str, Any]:
    from core.killswitch_matrix import KillSwitchMatrix
    KillSwitchMatrix(tenant_id=tenant_id).assert_can_execute(
        company_id=company_id,
        integration_id="github",
        external_communication=(method.upper() != "GET"),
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
    try:
        ref_data = _gh_request("GET", f"/repos/{repo}/git/ref/heads/{base_branch}", token, tenant_id=tenant_id, company_id=company_id)
        base_sha = ref_data["object"]["sha"]
        _gh_request("POST", f"/repos/{repo}/git/refs", token, {"ref": f"refs/heads/{safe_branch}", "sha": base_sha}, tenant_id=tenant_id, company_id=company_id)
        for fobj in files or []:
            fpath = str(fobj.get("path") or "").lstrip("/")
            safe_content = str(redact_value(str(fobj.get("content") or ""), [token]))
            content_b64 = base64.b64encode(safe_content.encode("utf-8")).decode("ascii")
            commit_msg = str(redact_value(f"chore(coworker): update {fpath}", [token]))
            _gh_request("PUT", f"/repos/{repo}/contents/{fpath}", token, {
                "message": commit_msg,
                "content": content_b64,
                "branch": safe_branch,
            }, tenant_id=tenant_id, company_id=company_id)
        pr = _gh_request("POST", f"/repos/{repo}/pulls", token, {
            "title": safe_title,
            "body": safe_body,
            "head": safe_branch,
            "base": base_branch,
        }, tenant_id=tenant_id, company_id=company_id)
        return {
            "success": True,
            "status": "PR_OPENED",
            "pr_number": pr.get("number"),
            "pr_url": pr.get("html_url"),
            "branch": safe_branch,
        }
    except urllib.error.HTTPError as exc:
        err = redact_value(exc.read().decode("utf-8", errors="replace")[:200], [token])
        return {"success": False, "status": "ERROR", "code": f"GITHUB_HTTP_{exc.code}", "message": err}
    except Exception as exc:
        return {"success": False, "status": "ERROR", "code": "GITHUB_ERROR", "message": redact_value(str(exc), [token])}
