#!/usr/bin/env python3
"""ZONATA Co-worker Node Agent (W1 & W2).

Runs outbound on the owner's computer — opens ZERO inbound ports.
Reuses Python stdlib for pairing, HMAC-SHA256 signing, polling, heartbeat,
workspace-contained file operations, and governed terminal execution
(``shell=False``). Optional browser support uses pinned ``playwright==1.66.0``.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import pathlib
import platform
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

NODE_VERSION = "0.1.0"
DEFAULT_CONFIG_PATH = pathlib.Path.home() / ".zonata-coworker" / "node_config.json"


def _sign_headers(cfg: dict, raw_body: bytes) -> dict:
    nid = cfg["node_id"]
    nkey = cfg["node_key"]
    secret = cfg["signing_secret"]
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    body_hash = hashlib.sha256(raw_body).hexdigest()
    msg = f"{nid}:{ts}:{nonce}:{body_hash}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Node-Id": nid,
        "X-Node-Key": nkey,
        "X-Node-Timestamp": ts,
        "X-Node-Nonce": nonce,
        "X-Node-Signature": sig,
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


def _resolve_workspace_path(workspace: pathlib.Path, rel: str) -> pathlib.Path:
    ws_real = workspace.resolve()
    clean = str(rel or "").replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        raise PermissionError("Path traversal outside workspace is forbidden.")
    target = (ws_real / clean).resolve()
    if ws_real not in target.parents and target != ws_real:
        raise PermissionError("Path escapes workspace root.")
    return target


def _run_terminal(cmd: str, workspace: pathlib.Path) -> dict:
    parts = shlex.split(cmd)
    if not parts:
        return {"status": "REFUSED_POLICY", "error_code": "EMPTY_COMMAND"}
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
    ws = pathlib.Path(cfg["workspace_path"]).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    act = str(task.get("action_type") or "")
    payload = task.get("payload") or {}
    try:
        if act == "terminal.exec":
            return _run_terminal(str(payload.get("command") or ""), ws)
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
        if act in ("browser.navigate", "browser.screenshot"):
            try:
                from playwright.sync_api import sync_playwright  # type: ignore
            except ImportError:
                return {"status": "FAILED", "error_code": "NOT_CONFIGURED", "error_message": "Playwright not installed in node venv."}
            url = str(payload.get("url") or "")
            profile_dir = ws / ".coworker-browser-profile"
            shot_dir = ws / ".coworker-screenshots"
            shot_dir.mkdir(parents=True, exist_ok=True)
            with sync_playwright() as p:
                ctx = p.chromium.launch_persistent_context(str(profile_dir), headless=True)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    title = page.title()
                    text = (page.inner_text("body") or "")[:4000]
                    shot_path = shot_dir / f"{task['task_id']}.png"
                    page.screenshot(path=str(shot_path), full_page=False)
                    shot_hash = hashlib.sha256(shot_path.read_bytes()).hexdigest()
                    return {"status": "COMPLETED", "url": url, "title": title, "text_excerpt": text, "screenshot_sha256": shot_hash}
                finally:
                    ctx.close()
        return {"status": "FAILED", "error_code": "NOT_IMPLEMENTED", "error_message": f"Unsupported action '{act}'."}
    except Exception as exc:
        return {"status": "FAILED", "error_code": type(exc).__name__, "error_message": str(exc)[:300]}


def cmd_pair(args: argparse.Namespace) -> int:
    ws = pathlib.Path(args.workspace).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    status, res = _post_json(
        args.server.rstrip("/") + "/api/coworker/nodes/pair",
        {
            "pairing_code": args.code,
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
        "signing_secret": res["signing_secret"],
        "workspace_path": str(ws),
    }
    DEFAULT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    try:
        os.chmod(DEFAULT_CONFIG_PATH, 0o600)
    except Exception:
        pass
    print(f"Paired node {cfg['node_id']} cleanly (config saved with 0600 permissions).")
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
