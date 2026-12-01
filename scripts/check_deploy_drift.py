#!/usr/bin/env python3
"""
ZONATA Deploy-Branch Drift Gate (Step 11 Phase 0.4)
Fails closed if any service branch configured in render.yaml is behind
the canonical release branch (default: main).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Any, Dict, List

import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _resolve_git_ref(repo_root: pathlib.Path, branch_name: str) -> str | None:
    for candidate in (branch_name, f"origin/{branch_name}", f"refs/remotes/origin/{branch_name}"):
        proc = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return candidate
    return None


def check_deploy_drift(
    repo_root: pathlib.Path,
    render_file: pathlib.Path,
    release_branch: str = "main",
    max_behind: int = 0,
    fetch: bool = False,
) -> Dict[str, Any]:
    if not render_file.exists():
        return {"status": "FAIL", "error": f"Missing render file: {render_file}", "services": []}

    if fetch:
        subprocess.run(
            ["git", "fetch", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )

    release_ref = _resolve_git_ref(repo_root, release_branch)
    if not release_ref:
        return {"status": "FAIL", "error": f"Release branch '{release_branch}' not found", "services": []}

    render_cfg = yaml.safe_load(render_file.read_text(encoding="utf-8")) or {}
    services = render_cfg.get("services") or []
    if not services:
        return {"status": "FAIL", "error": "No services declared in render.yaml", "services": []}

    results: List[Dict[str, Any]] = []
    any_fail = False
    for svc in services:
        if not isinstance(svc, dict):
            continue
        name = str(svc.get("name") or "<unnamed>")
        branch = str(svc.get("branch") or "")
        if not branch:
            any_fail = True
            results.append({"service": name, "branch": None, "status": "FAIL", "reason": "No branch specified"})
            continue

        branch_ref = _resolve_git_ref(repo_root, branch)
        if not branch_ref:
            any_fail = True
            results.append({"service": name, "branch": branch, "status": "FAIL", "reason": f"Branch '{branch}' not resolvable"})
            continue

        proc = subprocess.run(
            ["git", "rev-list", "--left-right", "--count", f"{branch_ref}...{release_ref}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            any_fail = True
            results.append({"service": name, "branch": branch, "status": "FAIL", "reason": proc.stderr.strip()})
            continue

        ahead_s, behind_s = proc.stdout.strip().split()
        ahead, behind = int(ahead_s), int(behind_s)
        svc_ok = behind <= max_behind
        if not svc_ok:
            any_fail = True
        results.append({
            "service": name,
            "branch": branch,
            "release_branch": release_branch,
            "ahead": ahead,
            "behind": behind,
            "status": "PASS" if svc_ok else "FAIL",
        })

    return {
        "status": "FAIL" if any_fail else "PASS",
        "release_branch": release_branch,
        "render_file": str(render_file),
        "services": results,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check render.yaml deploy branch drift vs release branch.")
    parser.add_argument("--render-file", default=str(REPO_ROOT / "render.yaml"))
    parser.add_argument("--release-branch", default="main")
    parser.add_argument("--max-behind", type=int, default=0)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args(argv)

    res = check_deploy_drift(
        repo_root=REPO_ROOT,
        render_file=pathlib.Path(args.render_file),
        release_branch=args.release_branch,
        max_behind=args.max_behind,
        fetch=args.fetch,
    )
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
