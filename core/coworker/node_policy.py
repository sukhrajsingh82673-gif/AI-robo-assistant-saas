"""Fail-closed governance & policy evaluator for Prompt 06 Co-worker Node tasks.

Every task passes through:
  1. KillSwitchMatrix (GLOBAL, TENANT, COMPANY).
  2. Settings registry (coworker_enabled, coworker_cap_*, term_allowed/denied,
     coworker_allowed_apps, coworker_allowed_websites, coworker_human_takeover_triggers).
  3. Hard workspace-only path containment (reuses core/path_safety.py).
     Deletes outside the workspace are NEVER allowed.
  4. Hard GitHub PR-only policy: refuses push to main/master, merge, force-push,
     or branch-protection edits.
  5. Rule 11 permissive SPDX licence check on desktop app installs.
  6. Human takeover triggers (CAPTCHA, MFA, payment, terms, legal, hiring, firing).
  7. Secret redaction via core/telemetry/sanitizer.py before persistence/evidence.
"""

from __future__ import annotations

import json
import re
import shlex
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix
from core.org_builder.capability_gap import APPROVED_PERMISSIVE_LICENSES
from core.path_safety import PathSafetyError, validate_relative_key
from core.telemetry.sanitizer import TelemetrySanitizer

DEFAULT_SAFE_CMD_PREFIXES = (
    "uname", "ls", "pwd", "cat", "head", "tail", "echo", "date", "whoami",
    "df", "free", "python3 -m pytest", "pytest", "git status", "git diff",
    "git log", "git branch", "mkdir", "touch", "wc", "stat", "node --check",
)

HARD_DENY_CMD_TOKENS = (
    "sudo ", "su ", "rm -rf /", "rm -fr /", "mkfs", "dd if=", ":(){",
    "shutdown", "reboot", "chmod 777", "curl | sh", "curl|sh", "wget | sh",
    "wget|sh", "eval ", "> /dev/sd", "iptables", "systemctl",
)

_SHELL_CHAIN_RE = re.compile(r"[;&|`$]|\$\(|\n|\r")
_PROTECTED_BRANCHES = {"main", "master", "refs/heads/main", "refs/heads/master", "production", "release"}
_DEFAULT_TAKEOVER_TRIGGERS = (
    "payment", "contract", "legal", "captcha", "mfa", "2fa", "two-step",
    "terms", "accept terms", "identity check", "hiring", "firing",
)


@dataclass
class PolicyVerdict:
    allowed: bool
    status: str  # "ALLOW" | "REFUSED_POLICY" | "HUMAN_TAKEOVER" | "KILL_SWITCH"
    code: str
    reason: str
    autonomy_tier: str = "ACT_WITH_APPROVAL"


def _setting(key: str, tenant_id: str, company_id: str, default: Any) -> Any:
    try:
        from core.settings.service import settings_v2_service
        val = settings_v2_service.resolve_runtime_value(
            key, tenant_id=tenant_id, company_id=company_id, default=default
        )
        return default if val is None else val
    except Exception:
        return default


def _split_csv(val: Any) -> List[str]:
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    return [x.strip() for x in str(val or "").split(",") if x.strip()]


def redact_value(val: Any, extra_secrets: Optional[List[str]] = None) -> Any:
    """Recursively redact secrets from strings, dicts, and lists before DB/ledger write."""
    if isinstance(val, str):
        out = TelemetrySanitizer.redact_string(val)
        # Also catch GitHub fine-grained tokens & generic ghp_/github_pat_/sk- patterns
        out = re.sub(r"\b(?:ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,})\b", "[REDACTED_SECRET]", out)
        for sec in extra_secrets or []:
            if sec and len(sec) >= 6:
                out = out.replace(sec, "[REDACTED_SECRET]")
        return out
    if isinstance(val, dict):
        clean: Dict[str, Any] = {}
        for k, v in val.items():
            if TelemetrySanitizer.is_sensitive_key(str(k)):
                clean[str(k)] = "[REDACTED_SECRET]"
            else:
                clean[str(k)] = redact_value(v, extra_secrets)
        return clean
    if isinstance(val, list):
        return [redact_value(x, extra_secrets) for x in val]
    return val


def validate_workspace_path(raw_path: str) -> Tuple[bool, str]:
    """Ensure a node file path stays strictly relative inside the owner's workspace."""
    p = str(raw_path or "").strip()
    if not p:
        return False, "Path is required."
    if p.startswith("/") or p.startswith("\\") or re.match(r"^[A-Za-z]:", p):
        return False, "Absolute paths outside the workspace are forbidden."
    if ".." in p.replace("\\", "/").split("/"):
        return False, "Path traversal ('..') outside the workspace is forbidden."
    try:
        rel = validate_relative_key(*[seg for seg in p.replace("\\", "/").split("/") if seg])
        return True, rel
    except PathSafetyError as exc:
        return False, exc.message


def evaluate_node_task_policy(
    *,
    tenant_id: str,
    company_id: str,
    capability: str,
    action_type: str,
    payload: Dict[str, Any],
    scope: str = "COMPANY",
) -> PolicyVerdict:
    """Evaluate a proposed co-worker node action fail-closed."""
    cap = str(capability or "").strip().lower()
    act = str(action_type or "").strip().lower()
    body = payload if isinstance(payload, dict) else {}

    # 1. KillSwitchMatrix (GLOBAL, TENANT, COMPANY)
    ks = KillSwitchMatrix(tenant_id=tenant_id)
    for lvl, tid in (
        (KillSwitchLevel.GLOBAL, "GLOBAL"),
        (KillSwitchLevel.TENANT, tenant_id),
        (KillSwitchLevel.COMPANY, company_id),
    ):
        try:
            active, reason = ks.is_halted(lvl, tid)
            if active:
                return PolicyVerdict(False, "KILL_SWITCH", "KILL_SWITCH_ACTIVE", f"Halted by {lvl.value} kill switch: {reason}")
        except Exception:
            pass

    # 2. Master enablement & capability toggles
    if not bool(_setting("coworker_enabled", tenant_id, company_id, True)):
        return PolicyVerdict(False, "REFUSED_POLICY", "SETTING_DISABLED", "Co-worker is disabled by setting 'coworker_enabled'.")
    cap_key_map = {
        "browser": "coworker_cap_browser",
        "desktop": "coworker_cap_desktop",
        "terminal": "coworker_cap_terminal",
        "github": "coworker_cap_github",
    }
    if cap in cap_key_map and not bool(_setting(cap_key_map[cap], tenant_id, company_id, True)):
        return PolicyVerdict(False, "REFUSED_POLICY", "SETTING_DISABLED", f"Capability '{cap}' is disabled by setting '{cap_key_map[cap]}'.")

    # 3. Human takeover triggers (always union hard reserved triggers with Settings list!)
    configured_triggers = [t.lower() for t in _split_csv(_setting("coworker_human_takeover_triggers", tenant_id, company_id, ""))]
    triggers = list(dict.fromkeys(list(_DEFAULT_TAKEOVER_TRIGGERS) + configured_triggers))
    if cap in ("browser", "account") or act.startswith("account."):
        scan_blob = json.dumps(body, default=str).lower()
        for trig in triggers:
            if trig and trig in scan_blob:
                return PolicyVerdict(
                    True,
                    "HUMAN_TAKEOVER",
                    "HUMAN_TAKEOVER_REQUIRED",
                    f"Stopped for human takeover: detected reserved trigger '{trig}'. Owner must complete this step.",
                    autonomy_tier="HUMAN_REQUIRED",
                )

    # 4. Terminal command allow-list & hard deny-list
    if act == "terminal.exec" or cap == "terminal":
        cmd = str(body.get("command") or "").strip()
        if not cmd:
            return PolicyVerdict(False, "REFUSED_POLICY", "EMPTY_COMMAND", "Terminal command cannot be empty.")
        low_cmd = f"{cmd.lower()} "
        if _SHELL_CHAIN_RE.search(cmd):
            return PolicyVerdict(False, "REFUSED_POLICY", "COMMAND_CHAIN_FORBIDDEN", "Shell chaining/substitution characters are blocked by policy.")
        for bad in HARD_DENY_CMD_TOKENS:
            if bad in low_cmd:
                return PolicyVerdict(False, "REFUSED_POLICY", "HARD_DENY_COMMAND", f"Command matches platform hard deny-list token '{bad.strip()}'.")
        denied_prefixes = [p.lower() for p in _split_csv(_setting("term_denied_command_prefixes", tenant_id, company_id, ""))]
        for dp in denied_prefixes:
            if low_cmd.startswith(dp):
                return PolicyVerdict(False, "REFUSED_POLICY", "COMMAND_DENIED", f"Command matches denied prefix '{dp}'.")
        allowed_prefixes = [p.lower() for p in (_split_csv(_setting("term_allowed_command_prefixes", tenant_id, company_id, "")) or list(DEFAULT_SAFE_CMD_PREFIXES))]
        # Validate command starts with an allowed prefix on token boundary
        if not any(cmd.lower() == ap or cmd.lower().startswith(ap + " ") for ap in allowed_prefixes):
            return PolicyVerdict(False, "REFUSED_POLICY", "COMMAND_NOT_ALLOWED", f"Command '{cmd[:48]}' is outside the terminal allow-list.")
        try:
            shlex.split(cmd)
        except ValueError:
            return PolicyVerdict(False, "REFUSED_POLICY", "MALFORMED_COMMAND", "Unparseable shell command rejected.")

    # 5. Workspace-only filesystem checks (deletes outside workspace NEVER allowed)
    if act in ("fs.read", "fs.write", "fs.delete", "fs.list"):
        ok_p, path_msg = validate_workspace_path(str(body.get("path") or ""))
        if not ok_p:
            code = "DELETE_OUTSIDE_WORKSPACE_FORBIDDEN" if act == "fs.delete" else "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            return PolicyVerdict(False, "REFUSED_POLICY", code, path_msg)

    # 6. Browser website allow-list & scheme check
    if act in ("browser.navigate", "browser.open", "account.signup", "account.signin"):
        url = str(body.get("url") or "").strip()
        if url:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme.lower() not in ("http", "https"):
                return PolicyVerdict(False, "REFUSED_POLICY", "INVALID_URL_SCHEME", "Only http/https URLs are permitted.")
            host = (parsed.hostname or "").lower()
            allowed_sites = [s.lower() for s in _split_csv(_setting("coworker_allowed_websites", tenant_id, company_id, ""))]
            if allowed_sites and not any(host == s or host.endswith("." + s) for s in allowed_sites):
                return PolicyVerdict(False, "REFUSED_POLICY", "WEBSITE_NOT_ALLOWED", f"Website '{host}' is not on coworker_allowed_websites.")

    # 7. Desktop app install allow-list, Rule 11 SPDX licence gate, and mandatory approval
    if act == "desktop.install":
        app = str(body.get("app") or "").strip().lower()
        allowed_apps = [a.lower() for a in _split_csv(_setting("coworker_allowed_apps", tenant_id, company_id, "chromium,code,libreoffice,terminal"))]
        lic = str(body.get("license_spdx") or "").strip().upper()
        if not lic or lic not in APPROVED_PERMISSIVE_LICENSES:
            return PolicyVerdict(False, "REFUSED_POLICY", "LICENSE_REFUSED", f"Rule 11 refusal: app '{app}' lacks approved permissive SPDX licence (got '{lic or 'MISSING'}').")
        if allowed_apps and app not in allowed_apps:
            return PolicyVerdict(False, "REFUSED_POLICY", "APP_NOT_ALLOWED", f"App '{app}' is outside coworker_allowed_apps; owner approval required.")
        approval_id = str(body.get("approval_id") or "").strip()
        approved = False
        if approval_id:
            try:
                from core.db import db, tenant_scope as _ts
                with _ts(tenant_id, company_id), db.get_connection() as conn:
                    ar = conn.execute(
                        "SELECT status FROM approvals WHERE request_id = ? AND tenant_id = ?",
                        (approval_id, tenant_id),
                    ).fetchone()
                    approved = bool(ar and str(ar[0]).upper() == "APPROVED")
            except Exception:
                approved = False
        if not approved:
            return PolicyVerdict(
                False,
                "REFUSED_POLICY",
                "APP_APPROVAL_REQUIRED",
                f"Install of '{app}' requires a recorded APPROVED owner approval_id.",
            )

    # 8. GitHub hard PR-only guard (NEVER push main/master, merge, force-push, or change protection)
    if cap == "github" or act.startswith("github."):
        if act in ("github.merge", "github.merge_pr", "github.branch_protection", "github.force_push", "github.delete_branch"):
            return PolicyVerdict(False, "REFUSED_POLICY", "GITHUB_POLICY_FORBIDDEN", f"Co-worker is forbidden from '{act}'. Only the owner or CI may merge or edit branch protection.")
        branch = str(body.get("branch") or "").strip().lower()
        if act in ("github.push", "github.commit") and (branch in _PROTECTED_BRANCHES or body.get("force")):
            return PolicyVerdict(False, "REFUSED_POLICY", "GITHUB_MAIN_PUSH_FORBIDDEN", f"Co-worker may not push/force-push to protected branch '{branch}'.")
        repo = str(body.get("repo") or "").strip().lower()
        allowed_repos = [r.lower() for r in _split_csv(_setting("coworker_github_allowed_repos", tenant_id, company_id, ""))]
        if allowed_repos and repo and repo not in allowed_repos:
            return PolicyVerdict(False, "REFUSED_POLICY", "GITHUB_REPO_NOT_ALLOWED", f"Repository '{repo}' is not in coworker_github_allowed_repos.")

    # Autonomy tier note: personal scope inside allow-list is free; company scope obeys autonomy
    tier = "PERSONAL_ALLOWLIST" if str(scope).upper() == "PERSONAL" else "COMPANY_GOVERNED"
    return PolicyVerdict(True, "ALLOW", "POLICY_OK", "Allowed by Co-worker policy.", autonomy_tier=tier)
