#!/usr/bin/env python3
"""Cold-start smoke test for the real HTTP API (Final Phase 0).

Starts from an already-running server (CI starts it), then proves the product
boots and serves the core routes: readyz, register, login token, skills, MCP
servers, companies, logout, and old-token refusal.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid


def _req(method, url, token=None, body=None, timeout=30):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw.decode("utf-8", "replace")
        return exc.code, parsed


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080").rstrip("/")
    checks = {}
    deadline = time.time() + 90
    status = None
    while time.time() < deadline:
        try:
            status, _ = _req("GET", f"{base}/readyz")
            if status == 200:
                break
        except Exception:
            pass
        time.sleep(2)
    checks["readyz"] = status == 200
    if not checks["readyz"]:
        print(json.dumps({"status": "FAIL", "checks": checks}))
        return 1

    email = f"coldstart-{uuid.uuid4().hex[:10]}@example.com"
    password = "ColdStart!2026pass"
    reg_status, reg = _req("POST", f"{base}/api/auth/register", body={
        "email": email, "password": password, "name": "Cold Start",
        "tenant_name": "Cold Start Co",
    })
    checks["register"] = reg_status in (200, 201)
    token = (reg or {}).get("token") if isinstance(reg, dict) else None
    if not token:
        login_status, login = _req("POST", f"{base}/api/auth/login", body={
            "email": email, "password": password,
        })
        checks["login"] = login_status in (200, 201)
        token = (login or {}).get("token") if isinstance(login, dict) else None
    else:
        checks["login"] = True
    checks["token"] = bool(token)
    if not token:
        print(json.dumps({"status": "FAIL", "checks": checks}))
        return 1

    skills_status, skills = _req("GET", f"{base}/api/skills", token=token)
    checks["skills"] = skills_status == 200 and isinstance(skills, dict) and "agent_skills" in skills
    mcp_status, _ = _req("GET", f"{base}/api/mcp/servers", token=token)
    checks["mcp_servers"] = mcp_status == 200
    companies_status, _ = _req("GET", f"{base}/api/companies", token=token)
    checks["companies"] = companies_status == 200

    logout_status, _ = _req("POST", f"{base}/api/auth/logout", token=token, body={})
    checks["logout"] = logout_status in (200, 204)
    me_status, _ = _req("GET", f"{base}/api/auth/me", token=token)
    checks["old_token_refused"] = me_status in (401, 403)

    ok = all(checks.values())
    print(json.dumps({"status": "PASS" if ok else "FAIL", "checks": checks}, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
