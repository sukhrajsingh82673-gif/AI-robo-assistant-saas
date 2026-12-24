"""Fail-closed governance & policy evaluator for Prompt 06 Co-worker Node tasks.

Every task passes through:
  1. Canonical capability/action match check (explicit allow-map).
  2. KillSwitchMatrix (GLOBAL, TENANT, COMPANY) — fails CLOSED on any error.
  3. Settings registry (coworker_enabled, coworker_cap_*, term_allowed/denied,
     coworker_allowed_apps, coworker_allowed_websites, coworker_human_takeover_triggers).
  4. Browser URL policy for ALL browser/account actions (http/https only, blocks
     loopback/private/link-local/metadata IPs, enforces allowed-sites list).
  5. Human takeover triggers (CAPTCHA, MFA, payment, terms, legal, hiring, firing).
  6. Terminal policy-level confinement (shlex, no shell chaining/redirection/~/$,
     workspace-relative path validation, dangerous-argument blocks, bare python3/node
     removed from default allow-list). NOTE: This is policy-level confinement, NOT
     an OS sandbox; capability status is PARTIAL until a container/WSL sandbox exists.
  7. Workspace-only filesystem checks (deletes outside workspace NEVER allowed).
  8. Desktop app install allow-list, Rule 11 SPDX licence gate, and bound owner
     approval query (tenant, company, node, package, version, non-expired).
  9. GitHub hard PR-only policy (no push to main/master, merge, force-push, or
     branch-protection edits).
  10. Secret redaction via core/telemetry/sanitizer.py before persistence/evidence.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import re
import shlex
import socket
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from core.killswitch_matrix import KillSwitchLevel, KillSwitchMatrix
from core.net_safety import _is_blocked_ip
from core.org_builder.capability_gap import APPROVED_PERMISSIVE_LICENSES
from core.path_safety import PathSafetyError, validate_relative_key
from core.telemetry.sanitizer import TelemetrySanitizer

logger = logging.getLogger("zonata.coworker.policy")

# Bare python3/node/shells are intentionally excluded from defaults (can read anywhere).
DEFAULT_SAFE_CMD_PREFIXES = (
    "uname", "ls", "pwd", "cat", "head", "tail", "echo", "date", "whoami",
    "df", "free", "git status", "git diff", "git log", "git branch",
    "mkdir", "touch", "wc", "stat", "grep", "find", "tar", "gzip",
)

HARD_DENY_CMD_TOKENS = (
    "sudo ", "su ", "rm -rf /", "rm -fr /", "mkfs", "dd if=", ":(){",
    "shutdown", "reboot", "chmod 777", "curl | sh", "curl|sh", "wget | sh",
    "wget|sh", "eval ", "> /dev/sd", "iptables", "systemctl",
)

_INTERPRETER_BINS = frozenset({
    "python", "python3", "node", "sh", "bash", "zsh", "dash", "perl", "ruby", "php",
})

# Explicit canonical mapping: request capability MUST match the action's capability.
ACTION_TO_CAPABILITY: Dict[str, str] = {
    "terminal.exec": "terminal",
    "fs.read": "desktop",
    "fs.write": "desktop",
    "fs.list": "desktop",
    "fs.delete": "desktop",
    "desktop.open": "desktop",
    "desktop.install": "desktop",
    "desktop.uninstall": "desktop",
    "browser.navigate": "browser",
    "browser.open": "browser",
    "browser.screenshot": "browser",
    "browser.click": "browser",
    "browser.type": "browser",
    "browser.upload": "browser",
    "browser.download": "browser",
    "account.signup": "browser",
    "account.signin": "browser",
    "github.commit": "github",
    "github.push": "github",
    "github.pr": "github",
    "github.merge": "github",
    "github.merge_pr": "github",
    "github.branch_protection": "github",
    "github.force_push": "github",
    "github.delete_branch": "github",
}

# Actions not yet implemented on the node agent — server refuses to dispatch (HTTP 501).
NOT_IMPLEMENTED_ACTIONS = frozenset({
    "browser.click",
    "browser.type",
    "browser.upload",
    "browser.download",
    "account.signup",
    "account.signin",
    "desktop.open",
    "desktop.install",
    "desktop.uninstall",
    "github.commit",
    "github.push",
})

_URL_REQUIRED_ACTIONS = frozenset({"browser.navigate", "browser.open", "browser.screenshot"})
_SHELL_META_RE = re.compile(r"[;&|><`$\n\r~]|\$\(")
_PROTECTED_BRANCHES = {"main", "master", "refs/heads/main", "refs/heads/master", "production", "release"}
_DEFAULT_TAKEOVER_TRIGGERS = (
    "payment", "contract", "legal", "captcha", "mfa", "2fa", "two-step",
    "terms", "accept terms", "identity check", "hiring", "firing",
)
_METADATA_HOSTS = frozenset({"metadata.google.internal", "169.254.169.254"})
_FILE_ARG_CMDS = frozenset({
    "cat", "head", "tail", "ls", "wc", "stat", "mkdir", "touch", "find", "grep", "tar", "gzip",
})
# Explicit safe-flag ALLOW-LIST per command (replaces deny-list completely!).
# Any flag starting with '-' not listed here is refused with DANGEROUS_ARGUMENT_FORBIDDEN.
SAFE_SHORT_FLAGS: Dict[str, str] = {
    "cat": "nbsETv",
    "head": "ncqv",
    "tail": "ncqv",
    "ls": "alhdRSrt1",
    "pwd": "",
    "wc": "lwcLm",
    "stat": "ct",
    "echo": "n",
    "date": "uR",
    "whoami": "",
    "uname": "asnrvmpio",
    "df": "hkmT",
    "free": "hmgkb",
    "mkdir": "p",
    "touch": "",
    "grep": "inrRvclLwxEFHhoqsm",
    "tar": "cxtzjJvf",
    "gzip": "dkvlt123456789",
}
SAFE_LONG_FLAGS: Dict[str, frozenset] = {
    "cat": frozenset(),
    "head": frozenset({"--lines", "--bytes"}),
    "tail": frozenset({"--lines", "--bytes"}),
    "ls": frozenset(),
    "pwd": frozenset(),
    "wc": frozenset(),
    "stat": frozenset({"--format"}),
    "echo": frozenset(),
    "date": frozenset({"--utc"}),
    "whoami": frozenset(),
    "uname": frozenset(),
    "df": frozenset(),
    "free": frozenset(),
    "mkdir": frozenset(),
    "touch": frozenset(),
    "grep": frozenset(),
    "find": frozenset({"-maxdepth", "-mindepth", "-name", "-iname", "-type", "-size", "-empty", "-print"}),
    "tar": frozenset(),  # short flags [cxtzjJvf] only! blocks --checkpoint, --to-command, --use-compress-program, etc.
    "gzip": frozenset({"--decompress", "--keep", "--list", "--test", "--verbose"}),
}
SAFE_VALUE_FLAGS: Dict[str, frozenset] = {
    "head": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "tail": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "stat": frozenset({"-c", "--format"}),
    "grep": frozenset({"-m"}),
    "find": frozenset({"-maxdepth", "-mindepth", "-name", "-iname", "-type", "-size"}),
    "tar": frozenset({"-f"}),
}
_GIT_SAFE_SUBCMDS: Dict[str, frozenset] = {
    "status": frozenset({"-s", "--short", "-b", "--branch", "--porcelain"}),
    "diff": frozenset({"--stat", "--name-only", "--name-status", "--cached", "--staged"}),
    "log": frozenset({"-n", "--oneline", "--stat", "--max-count"}),
    "branch": frozenset({"-a", "-r", "-v", "--list"}),
    "show": frozenset({"--stat", "--name-only", "--name-status"}),
}


def _check_command_flags_allowlist(bin_name: str, args: List[str], *, check_path_fn: Any) -> Tuple[bool, str, str]:
    """Enforce explicit safe-flag allow-list for every command in the default allow-list."""
    if bin_name == "git":
        if not args or args[0].startswith("-"):
            # Block ALL top-level git flags (-C, -c, --git-dir, --work-tree, --exec-path, etc.)
            return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"Top-level git flag '{args[0] if args else ''}' is forbidden."
        subcmd = args[0].lower()
        allowed_git_flags = _GIT_SAFE_SUBCMDS.get(subcmd)
        if allowed_git_flags is None:
            return False, "COMMAND_NOT_ALLOWED", f"git subcommand '{subcmd}' is outside the safe read-only allow-list."
        i = 1
        while i < len(args):
            tok = args[i]
            if tok.startswith("-"):
                head = tok.split("=", 1)[0]
                if head not in allowed_git_flags:
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"git {subcmd} flag '{tok}' is not on the explicit safe-flag allow-list."
                if head in ("-n", "--max-count") and "=" not in tok:
                    i += 1
                    if i >= len(args) or not args[i].isdigit():
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"git {subcmd} {head} requires a numeric count."
            elif check_path_fn(tok):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN", f"git path '{tok}' escapes workspace."
            i += 1
        return True, "OK", "OK"

    if bin_name == "find":
        allowed_find = SAFE_LONG_FLAGS["find"]
        val_find = SAFE_VALUE_FLAGS["find"]
        i = 0
        while i < len(args):
            tok = args[i]
            if tok.startswith("-"):
                if tok not in allowed_find:
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"find flag '{tok}' is not on the explicit safe-flag allow-list."
                if tok in val_find:
                    i += 1
                    if i >= len(args):
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"find flag '{tok}' missing value."
                    if tok in ("-maxdepth", "-mindepth") and not args[i].isdigit():
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"find {tok} requires a non-negative integer."
            elif check_path_fn(tok):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN", f"find path '{tok}' escapes workspace."
            i += 1
        return True, "OK", "OK"

    if bin_name not in SAFE_SHORT_FLAGS:
        return False, "COMMAND_NOT_ALLOWED", f"Command '{bin_name}' has no safe-flag allow-list."

    short_ok = set(SAFE_SHORT_FLAGS[bin_name])
    long_ok = SAFE_LONG_FLAGS[bin_name]
    val_flags = SAFE_VALUE_FLAGS.get(bin_name, frozenset())
    is_file_cmd = bin_name in _FILE_ARG_CMDS

    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--" or (tok.startswith("--")):
            head = tok.split("=", 1)[0]
            if head not in long_ok:
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"{bin_name} flag '{tok}' is not on the explicit safe-flag allow-list."
            if "=" in tok and is_file_cmd and check_path_fn(tok.split("=", 1)[1]):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN", f"{bin_name} argument '{tok}' escapes workspace."
            if head in val_flags and "=" not in tok:
                i += 1
                if i >= len(args):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"{bin_name} flag '{head}' missing value."
        elif tok.startswith("-") and len(tok) > 1:
            # Allow numeric shorthand like head -5 / tail -10
            if bin_name in ("head", "tail") and tok[1:].isdigit():
                i += 1
                continue
            chars = tok[1:]
            if not all(ch in short_ok for ch in chars):
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"{bin_name} flag '{tok}' is not on the explicit safe-flag allow-list."
            # For tar, -f must be the last char in a cluster (blocks -f/etc/passwd or -Icmd)
            if bin_name == "tar" and "f" in chars:
                if not chars.endswith("f"):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"tar flag '{tok}' must separate archive path from flags."
                i += 1
                if i >= len(args) or check_path_fn(args[i]):
                    return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN", "tar archive path must stay inside the workspace."
            elif len(chars) == 1 and f"-{chars}" in val_flags:
                i += 1
                if i >= len(args):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"{bin_name} flag '{tok}' missing value."
            elif len(chars) > 1 and any(f"-{ch}" in val_flags for ch in chars[:-1]):
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN", f"{bin_name} combined flag '{tok}' is not permitted."
        elif is_file_cmd:
            if check_path_fn(tok):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN", f"Path '{tok}' escapes workspace."
        i += 1
    return True, "OK", "OK"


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
        out = re.sub(
            r"(?<![A-Za-z0-9])(?:ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,})",
            "[REDACTED_SECRET]",
            out,
        )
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
    if p.startswith(("/", "\\", "~")) or re.match(r"^[A-Za-z]:", p):
        return False, "Absolute or home-relative paths outside the workspace are forbidden."
    if ".." in p.replace("\\", "/").split("/"):
        return False, "Path traversal ('..') outside the workspace is forbidden."
    try:
        rel = validate_relative_key(*[seg for seg in p.replace("\\", "/").split("/") if seg])
        return True, rel
    except PathSafetyError as exc:
        return False, exc.message


def validate_browser_url(
    url: str,
    allowed_websites: Optional[List[str]] = None,
    *,
    resolve_dns: bool = True,
    fail_on_dns_error: bool = False,
) -> Tuple[bool, str, str]:
    """Validate browser URL: http/https only, no private/loopback/metadata IPs, allow-list."""
    raw = str(url or "").strip()
    if not raw:
        return False, "INVALID_URL_SCHEME", "URL is required."
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, "INVALID_URL_SCHEME", f"URL scheme '{parsed.scheme or 'missing'}' is forbidden; only http/https allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "INVALID_URL_SCHEME", "URL hostname is required."
    if host in _METADATA_HOSTS or host == "localhost" or host.endswith(".localhost"):
        return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN", f"Host '{host}' is blocked (loopback/metadata)."

    # Check literal IP address without DNS dependency
    literal_ip = False
    try:
        addr = ipaddress.ip_address(host)
        literal_ip = True
        if _is_blocked_ip(addr, allow_loopback=False):
            return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN", f"IP '{host}' is private, loopback, link-local, or reserved."
    except ValueError:
        pass

    # Optionally resolve DNS and block any private/loopback/link-local/metadata IP
    if resolve_dns and not literal_ip:
        try:
            port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            for _, _, _, _, sockaddr in infos:
                ip_raw = sockaddr[0].split("%", 1)[0]
                addr = ipaddress.ip_address(ip_raw)
                if _is_blocked_ip(addr, allow_loopback=False):
                    return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN", f"Host '{host}' resolves to blocked address '{addr}'."
        except ValueError:
            return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN", f"Host '{host}' resolved to an invalid address."
        except Exception:
            if fail_on_dns_error:
                return False, "DNS_RESOLUTION_FAILED", f"Could not safely resolve hostname '{host}'."

    allowed = [s.lower() for s in (allowed_websites or []) if s]
    if allowed and not any(host == s or host.endswith("." + s) for s in allowed):
        return False, "WEBSITE_NOT_ALLOWED", f"Website '{host}' is not on coworker_allowed_websites."
    return True, "OK", "URL permitted."


def _is_unsafe_path_token(arg: str) -> bool:
    s = str(arg or "").strip()
    if not s:
        return False
    if s.startswith(("/", "\\", "~")) or re.match(r"^[A-Za-z]:", s):
        return True
    norm = s.replace("\\", "/")
    if ".." in norm.split("/"):
        return True
    if any(ch in s for ch in ("*", "?", "[")) and ("/" in norm or ".." in norm):
        return True
    return False


def validate_terminal_command_policy(
    cmd: str,
    *,
    allowed_prefixes: List[str],
    denied_prefixes: List[str],
    has_command_approval: bool = False,
) -> Tuple[bool, str, str]:
    """Validate a terminal command strictly (no shell, no chaining, path & arg confinement)."""
    c = str(cmd or "").strip()
    if not c:
        return False, "EMPTY_COMMAND", "Terminal command cannot be empty."
    if _SHELL_META_RE.search(c):
        return False, "COMMAND_CHAIN_FORBIDDEN", "Shell chaining, pipes, redirects, ~, and variable expansion are forbidden."
    low_cmd = f"{c.lower()} "
    for bad in HARD_DENY_CMD_TOKENS:
        if bad in low_cmd:
            return False, "HARD_DENY_COMMAND", f"Command matches platform hard deny-list token '{bad.strip()}'."
    try:
        parts = shlex.split(c)
    except ValueError:
        return False, "MALFORMED_COMMAND", "Unparseable command rejected."
    if not parts:
        return False, "EMPTY_COMMAND", "Terminal command cannot be empty."

    bin_name = parts[0].lower()
    if "/" in bin_name or "\\" in bin_name:
        return False, "ABSOLUTE_BIN_FORBIDDEN", "Explicit executable paths are forbidden; use bare allow-listed command names."

    # Bare interpreters can read/exec anywhere — require explicit per-run owner approval
    if bin_name in _INTERPRETER_BINS and not has_command_approval:
        return False, "COMMAND_APPROVAL_REQUIRED", f"Interpreter '{bin_name}' is not in the default allow-list and requires per-run owner approval."

    for dp in [p.lower() for p in denied_prefixes if p]:
        if c.lower() == dp or c.lower().startswith(dp + " "):
            return False, "COMMAND_DENIED", f"Command matches denied prefix '{dp}'."

    norm_allowed = [p.lower() for p in allowed_prefixes if p]
    if not norm_allowed or not any(c.lower() == ap or c.lower().startswith(ap + " ") for ap in norm_allowed):
        return False, "COMMAND_NOT_ALLOWED", f"Command '{c[:48]}' is outside the terminal allow-list."

    # Explicit safe-flag allow-list (replaces deny-list completely!)
    ok_f, f_code, f_msg = _check_command_flags_allowlist(bin_name, parts[1:], check_path_fn=_is_unsafe_path_token)
    if not ok_f:
        return False, f_code, f_msg

    return True, "OK", "Command permitted by policy."


def get_effective_node_policy(tenant_id: str, company_id: str) -> Dict[str, Any]:
    """Return the single authoritative owner policy dict sent to the node on poll."""
    allowed_cmds = _split_csv(_setting("term_allowed_command_prefixes", tenant_id, company_id, ""))
    if not allowed_cmds:
        allowed_cmds = list(DEFAULT_SAFE_CMD_PREFIXES)
    # Strip bare interpreters from the effective default list sent to the node
    allowed_cmds = [p for p in allowed_cmds if p.strip().lower() not in _INTERPRETER_BINS]
    denied_cmds = _split_csv(_setting("term_denied_command_prefixes", tenant_id, company_id, ""))
    allowed_sites = _split_csv(_setting("coworker_allowed_websites", tenant_id, company_id, ""))
    allowed_apps = _split_csv(_setting("coworker_allowed_apps", tenant_id, company_id, "chromium,code,libreoffice,terminal"))
    policy = {
        "allowed_command_prefixes": allowed_cmds,
        "denied_command_prefixes": denied_cmds,
        "allowed_websites": allowed_sites,
        "allowed_apps": allowed_apps,
        "hard_deny_tokens": list(HARD_DENY_CMD_TOKENS),
    }
    policy["policy_sha256"] = hashlib.sha256(
        json.dumps(policy, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return policy


def _verify_bound_install_approval(
    *,
    tenant_id: str,
    company_id: str,
    node_id: str,
    app: str,
    version: str,
    approval_id: str,
) -> Tuple[bool, str, str]:
    """Verify parameterised approval bound to tenant, company, node, package, version, and expiry."""
    aid = str(approval_id or "").strip()
    if not aid:
        return False, "APP_APPROVAL_REQUIRED", f"Install of '{app}' requires a recorded APPROVED owner approval_id."
    if not str(node_id or "").strip():
        return False, "APP_APPROVAL_INVALID", "Install approval requires a target node_id."
    if not str(version or "").strip():
        return False, "APP_APPROVAL_INVALID", "Install approval requires an exact package version."
    try:
        from core.db import db, tenant_scope as _ts
        with _ts(tenant_id, company_id), db.get_connection() as conn:
            row = conn.execute(
                "SELECT status, action_desc, decided_at, requested_at "
                "FROM approvals WHERE request_id = ? AND tenant_id = ? AND company_id = ?",
                (aid, tenant_id, company_id),
            ).fetchone()
    except Exception as exc:
        logger.error("Desktop install approval lookup failed (fail-closed): %s", exc)
        return False, "APP_APPROVAL_INVALID", "Approval verification failed closed."
    if not row:
        return False, "APP_APPROVAL_INVALID", "Approval not found for this tenant and company."
    if str(row[0] or "").upper() != "APPROVED":
        return False, "APP_APPROVAL_INVALID", f"Approval status is '{row[0]}', not APPROVED."
    try:
        desc = json.loads(str(row[1] or "{}"))
        if not isinstance(desc, dict):
            return False, "APP_APPROVAL_INVALID", "Approval scope payload is malformed."
    except Exception:
        return False, "APP_APPROVAL_INVALID", "Approval scope payload is not valid JSON."
    if str(desc.get("action_type") or "").lower() != "desktop.install":
        return False, "APP_APPROVAL_INVALID", "Approval is not scoped to desktop.install."
    if str(desc.get("node_id") or "").strip() != str(node_id).strip():
        return False, "APP_APPROVAL_INVALID", "Approval is bound to a different node_id."
    if str(desc.get("app") or "").strip().lower() != str(app).strip().lower():
        return False, "APP_APPROVAL_INVALID", "Approval is bound to a different package."
    if str(desc.get("version") or "").strip() != str(version).strip():
        return False, "APP_APPROVAL_INVALID", "Approval is bound to a different package version."
    try:
        exp = float(desc.get("expires_at"))
    except (TypeError, ValueError):
        return False, "APP_APPROVAL_EXPIRED", "Approval lacks a valid expiration timestamp."
    if exp <= time.time():
        return False, "APP_APPROVAL_EXPIRED", "Approval has expired."
    return True, "OK", "Bound approval verified."


def evaluate_node_task_policy(
    *,
    tenant_id: str,
    company_id: str,
    capability: str,
    action_type: str,
    payload: Dict[str, Any],
    scope: str = "COMPANY",
    node_id: str = "",
) -> PolicyVerdict:
    """Evaluate a proposed co-worker node action fail-closed."""
    cap = str(capability or "").strip().lower()
    act = str(action_type or "").strip().lower()
    body = payload if isinstance(payload, dict) else {}

    # 1. Explicit capability <-> action match check
    canonical_cap = ACTION_TO_CAPABILITY.get(act)
    if not canonical_cap:
        return PolicyVerdict(False, "REFUSED_POLICY", "UNKNOWN_ACTION_TYPE", f"Action type '{act}' is not on the allowed action map.")
    if cap and cap != canonical_cap:
        return PolicyVerdict(
            False,
            "REFUSED_POLICY",
            "CAPABILITY_ACTION_MISMATCH",
            f"Capability '{cap}' does not match action '{act}' (requires '{canonical_cap}').",
        )
    cap = canonical_cap

    # 2. KillSwitchMatrix (GLOBAL, TENANT, COMPANY) — fails CLOSED on any error
    try:
        ks = KillSwitchMatrix(tenant_id=tenant_id)
        for lvl, tid in (
            (KillSwitchLevel.GLOBAL, "GLOBAL"),
            (KillSwitchLevel.TENANT, tenant_id),
            (KillSwitchLevel.COMPANY, company_id),
        ):
            if ks.is_activated(lvl, tid):
                return PolicyVerdict(
                    False,
                    "KILL_SWITCH",
                    "KILL_SWITCH_ACTIVE",
                    f"Halted by {lvl} kill switch.",
                )
    except Exception as exc:
        logger.error("KillSwitchMatrix check failed (failing closed) for tenant=%s company=%s: %s", tenant_id, company_id, exc)
        return PolicyVerdict(
            False,
            "KILL_SWITCH",
            "KILL_SWITCH_CHECK_FAILED",
            f"Kill switch state could not be verified ({type(exc).__name__}); denied fail-closed.",
        )

    # 3. Master enablement & capability toggles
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

    # 4. Browser URL policy for ALL browser/account actions (checked BEFORE takeover!)
    if cap == "browser" or act.startswith(("browser.", "account.")):
        raw_url = str(body.get("url") or "").strip()
        if raw_url or act in _URL_REQUIRED_ACTIONS:
            allowed_sites = _split_csv(_setting("coworker_allowed_websites", tenant_id, company_id, ""))
            ok_u, u_code, u_msg = validate_browser_url(raw_url, allowed_sites, resolve_dns=True, fail_on_dns_error=False)
            if not ok_u:
                return PolicyVerdict(False, "REFUSED_POLICY", u_code, u_msg)

    # 5. Human takeover triggers (always union hard reserved triggers with Settings list!)
    configured_triggers = [t.lower() for t in _split_csv(_setting("coworker_human_takeover_triggers", tenant_id, company_id, ""))]
    triggers = list(dict.fromkeys(list(_DEFAULT_TAKEOVER_TRIGGERS) + configured_triggers))
    if cap == "browser" or act.startswith("account."):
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

    # 6. Terminal command confinement & single allow-list
    if act == "terminal.exec" or cap == "terminal":
        eff_pol = get_effective_node_policy(tenant_id, company_id)
        ok_c, c_code, c_msg = validate_terminal_command_policy(
            str(body.get("command") or ""),
            allowed_prefixes=eff_pol["allowed_command_prefixes"],
            denied_prefixes=eff_pol["denied_command_prefixes"],
            has_command_approval=False,
        )
        if not ok_c:
            return PolicyVerdict(False, "REFUSED_POLICY", c_code, c_msg)

    # 7. Workspace-only filesystem checks (deletes outside workspace NEVER allowed)
    if act in ("fs.read", "fs.write", "fs.delete", "fs.list"):
        ok_p, path_msg = validate_workspace_path(str(body.get("path") or ""))
        if not ok_p:
            code = "DELETE_OUTSIDE_WORKSPACE_FORBIDDEN" if act == "fs.delete" else "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            return PolicyVerdict(False, "REFUSED_POLICY", code, path_msg)

    # 8. Desktop app install allow-list, Rule 11 SPDX licence gate, and bound owner approval
    if act == "desktop.install":
        app = str(body.get("app") or "").strip().lower()
        version = str(body.get("version") or "").strip()
        allowed_apps = [a.lower() for a in _split_csv(_setting("coworker_allowed_apps", tenant_id, company_id, "chromium,code,libreoffice,terminal"))]
        lic = str(body.get("license_spdx") or "").strip().upper()
        if not lic or lic not in APPROVED_PERMISSIVE_LICENSES:
            return PolicyVerdict(False, "REFUSED_POLICY", "LICENSE_REFUSED", f"Rule 11 refusal: app '{app}' lacks approved permissive SPDX licence (got '{lic or 'MISSING'}').")
        if allowed_apps and app not in allowed_apps:
            return PolicyVerdict(False, "REFUSED_POLICY", "APP_NOT_ALLOWED", f"App '{app}' is outside coworker_allowed_apps; owner approval required.")
        ok_a, a_code, a_msg = _verify_bound_install_approval(
            tenant_id=tenant_id,
            company_id=company_id,
            node_id=node_id,
            app=app,
            version=version,
            approval_id=str(body.get("approval_id") or ""),
        )
        if not ok_a:
            return PolicyVerdict(False, "REFUSED_POLICY", a_code, a_msg)

    # 9. GitHub hard PR-only guard (NEVER push main/master, merge, force-push, or change protection)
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

    tier = "PERSONAL_ALLOWLIST" if str(scope).upper() == "PERSONAL" else "COMPANY_GOVERNED"
    return PolicyVerdict(True, "ALLOW", "POLICY_OK", "Allowed by Co-worker policy.", autonomy_tier=tier)
