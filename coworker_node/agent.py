#!/usr/bin/env python3
"""ZONATA Co-worker Node Agent (Ed25519 identity + single server-supplied allow-list).

Runs outbound on the owner's computer — opens ZERO inbound ports.
Generates its own Ed25519 key pair locally (private key never leaves this PC;
stored with 0600 permissions). Sends ONLY the public key when pairing.

Security model:
  - Enforces the intersection of the server-delivered owner policy (allow-list,
    deny-list, allowed websites) and a small hardcoded hard-deny baseline.
  - NO hardcoded command allow-list authority exists in this file.
  - Missing policy fails closed.
  - Terminal confinement is POLICY-LEVEL (shlex, shell=False, realpath workspace
    containment, dangerous-argument blocks), NOT an OS sandbox (status: PARTIAL).
  - Browser actions validate scheme (http/https), block private/loopback/metadata
    IPs, enforce allowed websites, and check redirects & final URL.
  - Screenshots mask password and sensitive/payment fields and return PNG bytes
    so the server stores evidence in Records → Evidence.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import pathlib
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)

NODE_VERSION = "0.3.0"
DEFAULT_CONFIG_PATH = pathlib.Path.home() / ".zonata-coworker" / "node_config.json"

# Hardcoded hard-deny baseline ONLY (no hardcoded allow-list authority!).
HARD_DENY_TOKENS = (
    "sudo ", "su ", "rm -rf /", "rm -fr /", "mkfs", "dd if=", ":(){",
    "shutdown", "reboot", "chmod 777", "curl | sh", "curl|sh", "wget | sh",
    "wget|sh", "eval ", "> /dev/sd", "iptables", "systemctl",
)
_INTERPRETER_BINS = frozenset({
    "python", "python3", "node", "sh", "bash", "zsh", "dash", "perl", "ruby", "php",
})
_FILE_ARG_CMDS = frozenset({
    "cat", "head", "tail", "ls", "wc", "stat", "mkdir", "touch", "find", "grep", "tar", "gzip",
})
# Explicit safe-flag ALLOW-LIST per command (mirrors core/coworker/node_policy.py).
# Any flag starting with '-' not listed here is refused with DANGEROUS_ARGUMENT_FORBIDDEN.
SAFE_SHORT_FLAGS = {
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
SAFE_LONG_FLAGS = {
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
    "tar": frozenset(),
    "gzip": frozenset({"--decompress", "--keep", "--list", "--test", "--verbose"}),
}
SAFE_VALUE_FLAGS = {
    "head": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "tail": frozenset({"-n", "-c", "--lines", "--bytes"}),
    "stat": frozenset({"-c", "--format"}),
    "grep": frozenset({"-m"}),
    "find": frozenset({"-maxdepth", "-mindepth", "-name", "-iname", "-type", "-size"}),
    "tar": frozenset({"-f"}),
}
_GIT_SAFE_SUBCMDS = {
    "status": frozenset({"-s", "--short", "-b", "--branch", "--porcelain"}),
    "diff": frozenset({"--stat", "--name-only", "--name-status", "--cached", "--staged"}),
    "log": frozenset({"-n", "--oneline", "--stat", "--max-count"}),
    "branch": frozenset({"-a", "-r", "-v", "--list"}),
    "show": frozenset({"--stat", "--name-only", "--name-status"}),
}
_SHELL_META_RE = re.compile(r"[;&|><`$\n\r~]|\$\(")
_METADATA_HOSTS = frozenset({"metadata.google.internal", "169.254.169.254"})

# Playwright locators masked before every screenshot capture.
SENSITIVE_FIELD_SELECTORS = [
    'input[type="password"]',
    'input[autocomplete*="password" i]',
    'input[autocomplete*="cc-" i]',
    'input[autocomplete="one-time-code" i]',
    'input[name*="pass" i]',
    'input[name*="secret" i]',
    'input[name*="token" i]',
    'input[name*="card" i]',
    'input[name*="cvv" i]',
    'input[name*="ssn" i]',
    '[data-sensitive="true"]',
    '[data-mask="true"]',
]

CAPABILITY_STATUSES = {
    "terminal.exec": "PARTIAL",  # policy-level confinement, not OS sandbox
    "fs.read": "PARTIAL",
    "fs.write": "PARTIAL",
    "fs.list": "PARTIAL",
    "fs.delete": "PARTIAL",
    "browser.navigate": "UNVERIFIED_ON_REAL_HOST",
    "browser.open": "UNVERIFIED_ON_REAL_HOST",
    "browser.screenshot": "UNVERIFIED_ON_REAL_HOST",
    "browser.click": "NOT_IMPLEMENTED",
    "browser.type": "NOT_IMPLEMENTED",
    "browser.upload": "NOT_IMPLEMENTED",
    "browser.download": "NOT_IMPLEMENTED",
    "account.signup": "NOT_IMPLEMENTED",
    "account.signin": "NOT_IMPLEMENTED",
    "desktop.open": "NOT_IMPLEMENTED",
    "desktop.install": "NOT_IMPLEMENTED",
    "desktop.uninstall": "NOT_IMPLEMENTED",
    "github.commit": "NOT_IMPLEMENTED",
    "github.push": "NOT_IMPLEMENTED",
}


def _sign_headers(cfg: dict, raw_body: bytes) -> dict:
    nid = cfg["node_id"]
    nkey = cfg["node_key"]
    priv = load_pem_private_key(cfg["private_key_pem"].encode("utf-8"), password=None)
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    body_hash = hashlib.sha256(raw_body).hexdigest()
    msg = f"{nid}:{ts}:{nonce}:{body_hash}".encode("utf-8")
    sig_b64 = base64.b64encode(priv.sign(msg)).decode("ascii")
    return {
        "Content-Type": "application/json",
        "X-Node-Id": nid,
        "X-Node-Key": nkey,
        "X-Node-Timestamp": ts,
        "X-Node-Nonce": nonce,
        "X-Node-Signature": sig_b64,
    }


def _post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 20.0) -> tuple[int, dict]:
    raw = json.dumps(body).encode("utf-8")
    hdrs = dict(headers or {"Content-Type": "application/json"})
    req = urllib.request.Request(url, data=raw, method="POST", headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(txt) if txt.strip() else {})
    except urllib.error.HTTPError as err:
        txt = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(txt)
        except Exception:
            return err.code, {"error": txt}


def _signed_post(cfg: dict, path: str, body: dict) -> tuple[int, dict]:
    raw = json.dumps(body).encode("utf-8")
    return _post_json(cfg["server_url"].rstrip("/") + path, body, headers=_sign_headers(cfg, raw))


def _free_disk_mb(ws: pathlib.Path) -> int:
    try:
        return int(shutil.disk_usage(str(ws)).free // (1024 * 1024))
    except Exception:
        return 0


def _is_blocked_ip(addr: ipaddress._BaseAddress) -> bool:
    return (
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or str(addr) == "169.254.169.254"
        or not addr.is_global
    )


def _validate_browser_url(
    url: str,
    allowed_websites: list[str] | None = None,
    *,
    resolve_dns: bool = True,
) -> tuple[bool, str]:
    raw = str(url or "").strip()
    if not raw:
        return False, "INVALID_URL_SCHEME"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, "INVALID_URL_SCHEME"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in _METADATA_HOSTS or host == "localhost" or host.endswith(".localhost"):
        return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN"
    literal_ip = False
    try:
        addr = ipaddress.ip_address(host)
        literal_ip = True
        if _is_blocked_ip(addr):
            return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN"
    except ValueError:
        pass
    if resolve_dns and not literal_ip:
        try:
            port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            for _, _, _, _, sockaddr in infos:
                addr = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
                if _is_blocked_ip(addr):
                    return False, "WEBSITE_PRIVATE_OR_LOOPBACK_FORBIDDEN"
        except Exception:
            return False, "DNS_RESOLUTION_FAILED"
    allowed = [str(s).strip().lower() for s in (allowed_websites or []) if str(s).strip()]
    if allowed and not any(host == s or host.endswith("." + s) for s in allowed):
        return False, "WEBSITE_NOT_ALLOWED"
    return True, "OK"


def _check_redirect_target(url: str, allowed_websites: list[str] | None = None) -> tuple[bool, str]:
    """Validate every redirect hop and final URL against the same URL policy."""
    return _validate_browser_url(url, allowed_websites, resolve_dns=True)


def _resolve_workspace_path(workspace: pathlib.Path, rel: str) -> pathlib.Path:
    ws_real = pathlib.Path(os.path.realpath(str(workspace)))
    raw = str(rel or "").replace("\\", "/").strip()
    if not raw or raw.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", raw) or ".." in raw.split("/"):
        raise PermissionError("Path outside workspace is forbidden.")
    candidate = os.path.realpath(os.path.join(str(ws_real), raw))
    ws_prefix = str(ws_real)
    if candidate != ws_prefix and not candidate.startswith(ws_prefix + os.sep):
        raise PermissionError("Path escapes workspace root (including via symlink).")
    return pathlib.Path(candidate)


def _arg_escapes_workspace(arg: str, ws_real: pathlib.Path) -> bool:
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
    # Resolve symlinks inside workspace for every path-like argument!
    resolved = os.path.realpath(os.path.join(str(ws_real), s))
    ws_str = str(ws_real)
    if resolved != ws_str and not resolved.startswith(ws_str + os.sep):
        return True
    return False


def _check_local_command_policy(
    cmd: str,
    policy: dict | None,
    workspace: pathlib.Path,
) -> tuple[bool, str]:
    if not isinstance(policy, dict):
        return False, "POLICY_MISSING"
    allowed = [str(p).strip().lower() for p in (policy.get("allowed_command_prefixes") or []) if str(p).strip()]
    denied = [str(p).strip().lower() for p in (policy.get("denied_command_prefixes") or []) if str(p).strip()]
    if not allowed:
        return False, "ALLOWLIST_EMPTY"

    c = str(cmd or "").strip()
    if not c:
        return False, "EMPTY_COMMAND"
    if _SHELL_META_RE.search(c):
        return False, "COMMAND_CHAIN_FORBIDDEN"
    low = f"{c.lower()} "
    for bad in HARD_DENY_TOKENS:
        if bad in low:
            return False, "HARD_DENY_COMMAND"
    try:
        parts = shlex.split(c)
    except ValueError:
        return False, "MALFORMED_COMMAND"
    if not parts:
        return False, "EMPTY_COMMAND"
    bin_name = parts[0].lower()
    if "/" in bin_name or "\\" in bin_name:
        return False, "ABSOLUTE_BIN_FORBIDDEN"
    if bin_name in _INTERPRETER_BINS:
        return False, "COMMAND_APPROVAL_REQUIRED"
    for dp in denied:
        if c.lower() == dp or c.lower().startswith(dp + " "):
            return False, "COMMAND_DENIED"
    if not any(c.lower() == ap or c.lower().startswith(ap + " ") for ap in allowed):
        return False, "COMMAND_NOT_ALLOWED"

    ws_real = pathlib.Path(os.path.realpath(str(workspace)))
    args = parts[1:]
    if bin_name == "git":
        if not args or args[0].startswith("-"):
            return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
        subcmd = args[0].lower()
        allowed_git_flags = _GIT_SAFE_SUBCMDS.get(subcmd)
        if allowed_git_flags is None:
            return False, "COMMAND_NOT_ALLOWED"
        i = 1
        while i < len(args):
            tok = args[i]
            if tok.startswith("-"):
                head = tok.split("=", 1)[0]
                if head not in allowed_git_flags:
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
                if head in ("-n", "--max-count") and "=" not in tok:
                    i += 1
                    if i >= len(args) or not args[i].isdigit():
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
            elif _arg_escapes_workspace(tok, ws_real):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            i += 1
        return True, "OK"

    if bin_name == "find":
        allowed_find = SAFE_LONG_FLAGS["find"]
        val_find = SAFE_VALUE_FLAGS["find"]
        i = 0
        while i < len(args):
            tok = args[i]
            if tok.startswith("-"):
                if tok not in allowed_find:
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
                if tok in val_find:
                    i += 1
                    if i >= len(args):
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
                    if tok in ("-maxdepth", "-mindepth") and not args[i].isdigit():
                        return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
            elif _arg_escapes_workspace(tok, ws_real):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            i += 1
        return True, "OK"

    if bin_name not in SAFE_SHORT_FLAGS:
        return False, "COMMAND_NOT_ALLOWED"

    short_ok = set(SAFE_SHORT_FLAGS[bin_name])
    long_ok = SAFE_LONG_FLAGS[bin_name]
    val_flags = SAFE_VALUE_FLAGS.get(bin_name, frozenset())
    is_file_cmd = bin_name in _FILE_ARG_CMDS
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--" or tok.startswith("--"):
            head = tok.split("=", 1)[0]
            if head not in long_ok:
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
            if "=" in tok and is_file_cmd and _arg_escapes_workspace(tok.split("=", 1)[1], ws_real):
                return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            if head in val_flags and "=" not in tok:
                i += 1
                if i >= len(args):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
        elif tok.startswith("-") and len(tok) > 1:
            if bin_name in ("head", "tail") and tok[1:].isdigit():
                i += 1
                continue
            chars = tok[1:]
            if not all(ch in short_ok for ch in chars):
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
            if bin_name == "tar" and "f" in chars:
                if not chars.endswith("f"):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
                i += 1
                if i >= len(args) or _arg_escapes_workspace(args[i], ws_real):
                    return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
            elif len(chars) == 1 and f"-{chars}" in val_flags:
                i += 1
                if i >= len(args):
                    return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
            elif len(chars) > 1 and any(f"-{ch}" in val_flags for ch in chars[:-1]):
                return False, "DANGEROUS_ARGUMENT_FORBIDDEN"
        elif is_file_cmd and _arg_escapes_workspace(tok, ws_real):
            return False, "PATH_OUTSIDE_WORKSPACE_FORBIDDEN"
        i += 1
    return True, "OK"


def _run_terminal(cmd: str, workspace: pathlib.Path, policy: dict | None = None) -> dict:
    ok, code = _check_local_command_policy(cmd, policy, workspace)
    if not ok:
        return {"status": "REFUSED_POLICY", "error_code": code, "error_message": f"Node policy refused command ({code})."}
    parts = shlex.split(cmd)
    if platform.system().lower() == "windows":
        if not shutil.which("wsl"):
            return {"status": "FAILED", "error_code": "NOT_CONFIGURED", "error_message": "WSL not found on Windows host."}
        argv = ["wsl", "--"] + parts
    else:
        argv = parts
    proc = subprocess.run(argv, cwd=str(workspace), shell=False, capture_output=True, text=True, timeout=30)
    return {
        "status": "COMPLETED" if proc.returncode == 0 else "FAILED",
        "exit_code": proc.returncode,
        "output": (proc.stdout + proc.stderr)[:16000],
    }


def _execute_task(cfg: dict, task: dict) -> dict:
    ws = pathlib.Path(os.path.realpath(cfg["workspace_path"]))
    ws.mkdir(parents=True, exist_ok=True)
    act = str(task.get("action_type") or "").strip().lower()
    payload = task.get("payload") or {}
    policy = task.get("policy")
    allowed_sites = list((policy or {}).get("allowed_websites") or []) if isinstance(policy, dict) else []

    if CAPABILITY_STATUSES.get(act) == "NOT_IMPLEMENTED":
        return {"status": "FAILED", "error_code": "NOT_IMPLEMENTED", "error_message": f"Action '{act}' is NOT_IMPLEMENTED."}

    try:
        if act == "terminal.exec":
            return _run_terminal(str(payload.get("command") or ""), ws, policy)
        if act == "fs.write":
            target = _resolve_workspace_path(ws, str(payload.get("path") or ""))
            target.parent.mkdir(parents=True, exist_ok=True)
            data = str(payload.get("content") or "")
            target.write_text(data, encoding="utf-8")
            return {"status": "COMPLETED", "path": str(target.relative_to(ws)), "sha256": hashlib.sha256(data.encode("utf-8")).hexdigest()}
        if act == "fs.read":
            target = _resolve_workspace_path(ws, str(payload.get("path") or ""))
            return {"status": "COMPLETED", "content": target.read_text(encoding="utf-8")[:16000]}
        if act == "fs.delete":
            target = _resolve_workspace_path(ws, str(payload.get("path") or ""))
            if target == ws:
                return {"status": "REFUSED_POLICY", "error_code": "CANNOT_DELETE_WORKSPACE_ROOT"}
            if target.exists() and target.is_file():
                target.unlink()
            return {"status": "COMPLETED", "deleted": str(payload.get("path") or "")}
        if act in ("browser.navigate", "browser.open", "browser.screenshot"):
            url = str(payload.get("url") or "")
            ok_u, u_code = _validate_browser_url(url, allowed_sites, resolve_dns=True)
            if not ok_u:
                return {"status": "REFUSED_POLICY", "error_code": u_code, "error_message": f"Node URL policy refused '{url}' ({u_code})."}
            try:
                from playwright.sync_api import sync_playwright  # type: ignore
            except ImportError:
                return {"status": "FAILED", "error_code": "NOT_CONFIGURED", "error_message": "Playwright not installed in node venv."}
            profile_dir = ws / ".coworker-browser-profile"
            shot_dir = ws / ".coworker-screenshots"
            shot_dir.mkdir(parents=True, exist_ok=True)
            with sync_playwright() as p:
                ctx = p.chromium.launch_persistent_context(str(profile_dir), headless=True)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    blocked_redirect: list[str] = []

                    def _route_guard(route):
                        req_url = route.request.url
                        ok_r, r_code = _check_redirect_target(req_url, allowed_sites)
                        if not ok_r:
                            blocked_redirect.append(r_code)
                            route.abort()
                        else:
                            route.continue_()

                    page.route("**/*", _route_guard)
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    final_url = str(page.url or "")
                    ok_f, f_code = _check_redirect_target(final_url, allowed_sites)
                    if blocked_redirect or not ok_f:
                        return {
                            "status": "REFUSED_POLICY",
                            "error_code": f_code if not ok_f else blocked_redirect[0],
                            "error_message": "Redirect or final URL blocked by policy.",
                        }
                    title = page.title()
                    text = (page.inner_text("body") or "")[:4000]
                    shot_path = shot_dir / f"{task['task_id']}.png"
                    mask_locator = page.locator(",".join(SENSITIVE_FIELD_SELECTORS))
                    page.screenshot(path=str(shot_path), full_page=False, mask=[mask_locator], mask_color="#111111")
                    png_bytes = shot_path.read_bytes()
                    shot_hash = hashlib.sha256(png_bytes).hexdigest()
                    out = {
                        "status": "COMPLETED",
                        "url": final_url,
                        "title": title,
                        "text_excerpt": text,
                        "screenshot_sha256": shot_hash,
                        "masked_sensitive_fields": True,
                    }
                    if len(png_bytes) <= 2 * 1024 * 1024:
                        out["screenshot_png_b64"] = base64.b64encode(png_bytes).decode("ascii")
                    return out
                finally:
                    ctx.close()
        return {"status": "FAILED", "error_code": "NOT_IMPLEMENTED", "error_message": f"Unsupported action '{act}'."}
    except PermissionError as exc:
        return {"status": "REFUSED_POLICY", "error_code": "NODE_POLICY_REFUSED", "error_message": str(exc)[:300]}
    except Exception as exc:
        return {"status": "FAILED", "error_code": type(exc).__name__, "error_message": str(exc)[:300]}


def cmd_pair(args: argparse.Namespace) -> int:
    ws = pathlib.Path(args.workspace).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    priv_pem = priv.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode("utf-8")

    status, res = _post_json(
        args.server.rstrip("/") + "/api/coworker/nodes/pair",
        {
            "pairing_code": args.code,
            "public_key": pub_b64,
            "label": args.label or platform.node(),
            "platform": platform.system().lower(),
            "node_version": NODE_VERSION,
            "workspace_path": str(ws),
        },
    )
    if status not in (200, 201) or not res.get("success"):
        print(f"Pairing failed ({status}): {res}", file=sys.stderr)
        return 1
    cfg = {
        "server_url": args.server.rstrip("/"),
        "node_id": res["node_id"],
        "node_key": res["node_key"],
        "private_key_pem": priv_pem,
        "workspace_path": str(ws),
    }
    DEFAULT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    try:
        os.chmod(DEFAULT_CONFIG_PATH, 0o600)
    except Exception:
        pass
    print(f"Paired node {cfg['node_id']} with Ed25519 identity (private key kept locally at 0600).")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if not DEFAULT_CONFIG_PATH.exists():
        print("Node not paired yet. Run: python agent.py pair --server <URL> --code <CODE> --workspace <DIR>", file=sys.stderr)
        return 1
    cfg = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    ws = pathlib.Path(cfg["workspace_path"]).resolve()
    backoff = 2.0
    print(f"Co-worker node {cfg['node_id']} polling {cfg['server_url']} (workspace: {ws})")
    while True:
        try:
            st_hb, hb = _signed_post(cfg, "/api/coworker/nodes/heartbeat", {
                "free_disk_mb": _free_disk_mb(ws),
                "node_version": NODE_VERSION,
                "current_task": "",
            })
            if st_hb in (401, 403):
                print(f"Node rejected/revoked ({st_hb}): {hb}. Exiting.", file=sys.stderr)
                return 2
            st_p, poll = _signed_post(cfg, "/api/coworker/nodes/poll", {"max_items": 3})
            if st_p == 200:
                backoff = 2.0
                for task in poll.get("tasks") or []:
                    res = _execute_task(cfg, task)
                    _signed_post(cfg, f"/api/coworker/nodes/tasks/{task['task_id']}/result", res)
            time.sleep(max(2.0, float(args.interval)))
        except KeyboardInterrupt:
            print("Shutting down node.")
            return 0
        except Exception as exc:
            print(f"Connection issue ({exc}); backing off {backoff:.1f}s")
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 60.0)


def main() -> int:
    parser = argparse.ArgumentParser(description="ZONATA Co-worker Node Agent")
    sub = parser.add_subparsers(dest="command", required=True)
    p_pair = sub.add_parser("pair")
    p_pair.add_argument("--server", required=True)
    p_pair.add_argument("--code", required=True)
    p_pair.add_argument("--workspace", default=str(pathlib.Path.home() / "zonata-workspace"))
    p_pair.add_argument("--label", default="")
    p_pair.set_defaults(func=cmd_pair)
    p_run = sub.add_parser("run")
    p_run.add_argument("--interval", type=float, default=5.0)
    p_run.set_defaults(func=cmd_run)
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
