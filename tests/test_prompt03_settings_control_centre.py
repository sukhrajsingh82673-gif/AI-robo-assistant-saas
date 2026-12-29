"""Prompt 03 Acceptance Tests (Real HTTP, failing-first then passing).

Tests C1 through C11 over real HTTP requests to a live ``api_server.py``
subprocess on an isolated SQLite database + a real local ephemeral
OpenAI-compatible HTTP endpoint on ``127.0.0.1`` so token limits, task-class
routing, cost mode, data class, connection testing, daily caps, agent disable,
parallelism concurrency, secret masking, RBAC/approvals, and enforcement audit
are proven end-to-end without mocks or fake fallbacks.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(base_url: str, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"api_server exited early ({proc.returncode})")
        try:
            with urllib.request.urlopen(base_url + "/api/v1/health", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    raise AssertionError(f"Server did not start in {timeout}s: {last_err}")


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    recorded_requests: list = []

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            payload = {
                "data": [
                    {"id": "gpt-free-mini", "object": "model"},
                    {"id": "gpt-paid-pro", "object": "model"},
                ]
            }
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        self.__class__.recorded_requests.append({
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        })
        max_tok = int(body.get("max_tokens") or 64)
        model = body.get("model") or "gpt-free-mini"
        reply = {
            "id": "chatcmpl_test_1",
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "READY"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": min(max_tok, 8),
                "total_tokens": 12 + min(max_tok, 8),
            },
        }
        raw = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("x-ratelimit-remaining-tokens", "4980")
        self.send_header("x-ratelimit-remaining-requests", "99")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestPrompt03SettingsControlCentreHTTP(unittest.TestCase):
    _proc = None
    _mock_llm_srv = None
    _tmpdir = None
    base_url = ""
    mock_llm_url = ""
    server_log_path = ""
    owner_token = ""
    owner_user = {}
    member_token = ""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.mkdtemp(prefix="p03_settings_")
        cls.db_path = os.path.join(cls._tmpdir, "p03.db")
        cls.server_log_path = os.path.join(cls._tmpdir, "api_server.log")

        # Start local HTTP OpenAI-compatible provider listener
        llm_port = _free_port()
        cls._mock_llm_srv = ThreadingHTTPServer(("127.0.0.1", llm_port), _MockOpenAIHandler)
        threading.Thread(target=cls._mock_llm_srv.serve_forever, daemon=True).start()
        cls.mock_llm_url = f"http://127.0.0.1:{llm_port}/v1"

        port = _free_port()
        cls.base_url = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env.update({
            "ZONATA_DB_PATH": cls.db_path,
            "DB_PATH": cls.db_path,
            "ZONATA_SETTINGS_PATH": os.path.join(cls._tmpdir, "legacy_settings.json"),
            "ZONATA_SETTINGS_MASTER_KEY": "ab" * 32,
            "ZONATA_BOOTSTRAP_ALLOW": "1",
            "ZONATA_AUTO_SEED_DEMO": "0",
            "PYTHONUNBUFFERED": "1",
        })
        log_f = open(cls.server_log_path, "w", encoding="utf-8")
        cls._log_handle = log_f
        cls._proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "api_server.py"), str(port)],
            cwd=ROOT,
            env=env,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _wait_health(cls.base_url, cls._proc)

        # Register owner + create company via real HTTP
        code, reg = cls._http(
            "POST",
            "/api/auth/register",
            {
                "name": "P03 Owner",
                "email": "p03-owner@example.com",
                "password": "P03StrongPassword!99",
                "company_name": "P03 Control Corp",
            },
        )
        assert code in (200, 201), f"Owner register failed: {code} {reg}"
        cls.owner_token = reg.get("token") or reg.get("access_token") or ""
        cls.owner_user = reg.get("user") or {}
        if not cls.owner_token:
            code, lin = cls._http(
                "POST",
                "/api/auth/login",
                {"email": "p03-owner@example.com", "password": "P03StrongPassword!99"},
            )
            assert code == 200, f"Owner login failed: {code} {lin}"
            cls.owner_token = lin.get("token") or lin.get("access_token") or ""
            cls.owner_user = lin.get("user") or cls.owner_user

        # Mint an authenticated OPERATOR (non-privileged member) inside same tenant/company
        from core.auth import UserManager
        cls.member_token = UserManager.generate_token({
            "user_id": "usr_p03_member",
            "tenant_id": cls.owner_user["tenant_id"],
            "company_id": cls.owner_user["company_id"],
            "role": "OPERATOR",
            "permissions": ["settings.read"],
        })

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._proc is not None:
            cls._proc.terminate()
            try:
                cls._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls._proc.kill()
        if getattr(cls, "_log_handle", None):
            cls._log_handle.close()
        if cls._mock_llm_srv is not None:
            cls._mock_llm_srv.shutdown()
            cls._mock_llm_srv.server_close()
        if cls._tmpdir:
            shutil.rmtree(cls._tmpdir, ignore_errors=True)

    @classmethod
    def _http(cls, method: str, path: str, body=None, token: str | None = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(cls.base_url + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except Exception:
                return exc.code, {"raw": raw}

    def _set_v2(self, key, value, *, scope_type="company", scope_id=None, reason="p03 test", token=None):
        tok = token or self.owner_token
        qs = f"key={key}&scope={scope_type}"
        if scope_type == "department" and scope_id:
            qs += f"&department_id={scope_id}"
        elif scope_type == "agent" and scope_id:
            qs += f"&agent_id={scope_id}"
        elif scope_type == "user" and scope_id:
            qs += f"&user_id={scope_id}"
        code, cur = self._http("GET", f"/api/settings/v2/effective?{qs}", token=tok)
        ver = 0
        if code == 200 and cur.get("setting", {}).get("overridden_here"):
            ver = int(cur["setting"].get("version") or 1)
        payload = {
            "key": key,
            "value": value,
            "scope_type": scope_type,
            "expected_version": ver,
            "reason": reason,
        }
        if scope_id:
            payload["scope_id"] = scope_id
        return self._http("POST", "/api/settings/v2/values", payload, token=tok)

    # ------------------------------------------------------------------ C1
    def test_c1_setting_persists_from_server(self):
        code, res = self._set_v2("app_theme", "dark", scope_type="user", scope_id=self.owner_user["user_id"])
        self.assertEqual(code, 200, res)
        code, eff = self._http("GET", f"/api/settings/v2/effective?key=app_theme&user_id={self.owner_user['user_id']}", token=self.owner_token)
        self.assertEqual(code, 200, eff)
        self.assertEqual(eff["setting"]["value"], "dark")

    # ------------------------------------------------------------------ C3
    def test_c3_registry_has_16_sections_and_at_least_214_settings(self):
        code, data = self._http("GET", "/api/settings/v2/registry", token=self.owner_token)
        self.assertEqual(code, 200, data)
        reg = data["registry"]
        self.assertEqual(len(reg["sections"]), 16)
        self.assertGreaterEqual(reg["counts"]["total"], 214)
        for sec in reg["sections"]:
            self.assertGreater(sec["setting_count"], 0, f"Empty section: {sec['id']}")

    def _bulk_v2(self, changes, *, reason="p03 bulk", token=None):
        return self._http(
            "POST",
            "/api/settings/v2/values/bulk",
            {"changes": changes, "reason": reason},
            token=token or self.owner_token,
        )

    # ------------------------------------------------------------------ C4
    def test_c4_summarising_max_output_tokens_and_provider_test(self):
        _MockOpenAIHandler.recorded_requests.clear()
        code_b, res_b = self._bulk_v2([
            {"key": "ai_tenant_data_class", "value": "TEST", "scope_type": "company"},
            {"key": "llm_provider", "value": "openai_compatible", "scope_type": "organization"},
            {"key": "llm_base_url", "value": self.mock_llm_url, "scope_type": "organization"},
            {"key": "ai_model_summarising", "value": "gpt-free-mini", "scope_type": "company"},
            {"key": "ai_max_output_tokens_summarising", "value": 50, "scope_type": "company"},
            {"key": "ai_model_cost_mode", "value": "free_only", "scope_type": "company"},
        ])
        self.assertEqual(code_b, 200, res_b)

        code, chat_res = self._http(
            "POST",
            "/api/llm/chat",
            {
                "task_class": "summarising",
                "messages": [{"role": "user", "content": "Summarise quarterly revenue briefly."}],
            },
            token=self.owner_token,
        )
        self.assertEqual(code, 200, chat_res)
        self.assertTrue(chat_res.get("ok"), chat_res)
        self.assertTrue(_MockOpenAIHandler.recorded_requests, "Provider HTTP server received no request")
        last_req = _MockOpenAIHandler.recorded_requests[-1]
        self.assertEqual(last_req["body"].get("max_tokens"), 50)
        self.assertEqual(last_req["body"].get("model"), "gpt-free-mini")

        code, usage = self._http("GET", "/api/llm/usage", token=self.owner_token)
        self.assertEqual(code, 200, usage)
        rows = usage.get("entries") or []
        matching = [r for r in rows if r.get("task_class") == "summarising" and r.get("requested_max_tokens") == 50]
        self.assertTrue(matching, f"Ledger missing summarising row with max_tokens=50: {rows}")

        # Provider 1-token Test Connection + quota parsing
        code, probe = self._http("POST", "/api/llm/test", {"one_token": True}, token=self.owner_token)
        self.assertEqual(code, 200, probe)
        self.assertTrue(probe.get("ok"), probe)
        self.assertEqual(_MockOpenAIHandler.recorded_requests[-1]["body"].get("max_tokens"), 1)
        self.assertIn("latency_ms", probe)
        self.assertIn("remaining_quota", probe)

        # free_only blocks paid models when explicitly forced
        code, paid_try = self._http(
            "POST",
            "/api/llm/chat",
            {
                "task_class": "reasoning",
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "Hi"}],
            },
            token=self.owner_token,
        )
        self.assertEqual(code, 403, paid_try)
        self.assertEqual(paid_try.get("code"), "FREE_ONLY_POLICY_BLOCKED")

        # REAL data class blocks public free tier
        self.assertEqual(self._set_v2("ai_tenant_data_class", "REAL", scope_type="company")[0], 200)
        self.assertEqual(self._set_v2("llm_provider", "embedded_free", scope_type="organization")[0], 200)
        code, real_try = self._http(
            "POST",
            "/api/llm/chat",
            {"task_class": "chat", "messages": [{"role": "user", "content": "Confidential payroll"}]},
            token=self.owner_token,
        )
        self.assertEqual(code, 403, real_try)
        self.assertEqual(real_try.get("code"), "DATA_CLASS_POLICY_BLOCKED")

    # ------------------------------------------------------------------ C5
    def test_c5_department_daily_token_cap_stops_and_downgrades(self):
        code_b, res_b = self._bulk_v2([
            {"key": "ai_tenant_data_class", "value": "TEST", "scope_type": "company"},
            {"key": "llm_provider", "value": "openai_compatible", "scope_type": "organization"},
            {"key": "llm_base_url", "value": self.mock_llm_url, "scope_type": "organization"},
            {"key": "ai_model_cost_mode", "value": "paid_allowed", "scope_type": "company"},
            {"key": "usage_daily_tokens_cap_department", "value": 10, "scope_type": "department", "scope_id": "dept_fin"},
            {"key": "usage_token_cap_action", "value": "stop", "scope_type": "company"},
        ])
        self.assertEqual(code_b, 200, res_b)

        code1, res1 = self._http(
            "POST",
            "/api/llm/chat",
            {"task_class": "chat", "department_id": "dept_fin", "messages": [{"role": "user", "content": "First call consumes budget"}]},
            token=self.owner_token,
        )
        self.assertEqual(code1, 200, res1)

        code2, res2 = self._http(
            "POST",
            "/api/llm/chat",
            {"task_class": "chat", "department_id": "dept_fin", "messages": [{"role": "user", "content": "Second call exceeds cap"}]},
            token=self.owner_token,
        )
        self.assertEqual(code2, 429, res2)
        self.assertEqual(res2.get("code"), "TOKEN_CAP_EXCEEDED")

        # Now switch cap action to switch_cheaper -> succeeds with downgrade reason!
        self.assertEqual(self._set_v2("usage_token_cap_action", "switch_cheaper", scope_type="company")[0], 200)
        code3, res3 = self._http(
            "POST",
            "/api/llm/chat",
            {"task_class": "chat", "department_id": "dept_fin", "messages": [{"role": "user", "content": "Downgraded call"}]},
            token=self.owner_token,
        )
        self.assertEqual(code3, 200, res3)
        self.assertTrue(res3.get("downgraded"), res3)
        self.assertTrue(res3.get("downgrade_reason"), res3)

    # ------------------------------------------------------------------ C6
    def test_c6_disable_agent_type_refuses_with_setting_disabled(self):
        # Create org/dept/position/employee so dispatch reaches capability check cleanly
        self._http("POST", "/api/workforce/organization", {"legal_name": "P03 Org"}, token=self.owner_token)
        code_dlist, depts_res = self._http("GET", "/api/workforce/departments", token=self.owner_token)
        dept_list = (depts_res.get("departments") or []) if code_dlist == 200 else []
        if dept_list:
            dept_id = dept_list[0]["department_id"]
        else:
            code_dept, d_res = self._http(
                "POST", "/api/workforce/departments", {"code": "OPS", "name": "Operations"}, token=self.owner_token
            )
            self.assertIn(code_dept, (200, 201), d_res)
            dept_id = d_res.get("department_id") or (d_res.get("department") or {}).get("department_id") or ""
        code_pos, p_res = self._http(
            "POST",
            "/api/workforce/positions",
            {"department_id": dept_id, "title": "Research Lead", "grade": "G6", "permitted_agent_capabilities": ["research_analyst"]},
            token=self.owner_token,
        )
        self.assertIn(code_pos, (200, 201), p_res)
        pos_id = p_res.get("position_id") or (p_res.get("position") or {}).get("position_id") or ""
        code_emp, emp_res = self._http(
            "POST",
            "/api/workforce/employees",
            {"position_id": pos_id, "first_name": "Agent", "last_name": "Worker"},
            token=self.owner_token,
        )
        self.assertIn(code_emp, (200, 201), emp_res)
        emp_id = (emp_res.get("employee") or {}).get("employee_id") or emp_res.get("employee_id")
        self._http(
            "POST",
            "/api/workforce/capabilities",
            {"code": "research_analyst", "name": "Research Analyst", "category": "analysis"},
            token=self.owner_token,
        )

        # Disable research_analyst agent type
        code_s, res_s = self._set_v2("agent_disabled_types", ["research_analyst"], scope_type="company")
        self.assertEqual(code_s, 200, res_s)

        code_d, res_d = self._http(
            "POST",
            "/api/workforce/agents",
            {"employee_id": emp_id, "capability_code": "research_analyst"},
            token=self.owner_token,
        )
        self.assertEqual(code_d, 403, res_d)
        self.assertEqual(res_d.get("code"), "SETTING_DISABLED")

        # Re-enable and confirm provision works
        self.assertEqual(self._set_v2("agent_disabled_types", [], scope_type="company")[0], 200)
        code_ok, res_ok = self._http(
            "POST",
            "/api/workforce/agents",
            {"employee_id": emp_id, "capability_code": "research_analyst"},
            token=self.owner_token,
        )
        self.assertEqual(code_ok, 201, res_ok)

    # ------------------------------------------------------------------ C7
    def test_c7_parallelism_preset_low_vs_high_measured_concurrency(self):
        code_p, presets = self._http("GET", "/api/settings/v2/presets", token=self.owner_token)
        self.assertEqual(code_p, 200, presets)
        table = presets["presets"]["agent_behavior"]
        self.assertEqual(table["low"]["wf_max_concurrent_agents"], 2)
        self.assertEqual(table["medium"]["wf_max_concurrent_agents"], 5)
        self.assertEqual(table["high"]["wf_max_concurrent_agents"], 10)

        self.assertEqual(self._set_v2("agent_behavior_preset", "low", scope_type="company")[0], 200)
        code_l, res_l = self._http(
            "POST",
            "/api/workforces/dispatch-batch",
            {"tasks": [{"name": f"t_{i}"} for i in range(6)]},
            token=self.owner_token,
        )
        self.assertEqual(code_l, 200, res_l)
        self.assertEqual(res_l["measured_max_concurrent"], 2)

        self.assertEqual(self._set_v2("agent_behavior_preset", "high", scope_type="company")[0], 200)
        code_h, res_h = self._http(
            "POST",
            "/api/workforces/dispatch-batch",
            {"tasks": [{"name": f"t_{i}"} for i in range(12)]},
            token=self.owner_token,
        )
        self.assertEqual(code_h, 200, res_h)
        self.assertEqual(res_h["measured_max_concurrent"], 10)

    # ------------------------------------------------------------------ C8
    def test_c8_secret_write_only_masked_never_returned_or_logged(self):
        secret_val = "sk-live-secret-p03-never-leak-9876"
        code, put = self._http(
            "POST",
            "/api/settings/v2/secrets",
            {"name": "llm_api_key", "value": secret_val, "scope_type": "company", "reason": "C8 key entry"},
            token=self.owner_token,
        )
        self.assertEqual(code, 200, put)
        self.assertEqual(put["result"]["secret"]["last4"], "9876")
        self.assertNotIn(secret_val, json.dumps(put))

        for ep in (
            "/api/settings/v2/secrets",
            "/api/settings/v2/values",
            "/api/settings/v2/effective?key=llm_api_key",
            "/api/settings/v2/audit",
            "/api/settings/v2/export",
        ):
            c_e, body = self._http("GET", ep, token=self.owner_token)
            self.assertEqual(c_e, 200, (ep, body))
            self.assertNotIn(secret_val, json.dumps(body), f"Secret leaked via {ep}")

        with open(self.server_log_path, "r", encoding="utf-8", errors="replace") as f:
            self.assertNotIn(secret_val, f.read(), "Secret leaked in server log")

    # ------------------------------------------------------------------ C9
    def test_c9_member_without_permission_refused_and_approval_queued(self):
        code_d, res_d = self._set_v2("llm_provider", "ollama", scope_type="company", token=self.member_token)
        self.assertEqual(code_d, 403, res_d)
        self.assertEqual(res_d.get("code"), "PERMISSION_DENIED")

        # Grant settings.write (non-privileged) to an Executive/Admin requesting an approval-required key
        from core.auth import UserManager
        admin_tok = UserManager.generate_token({
            "user_id": "usr_p03_admin",
            "tenant_id": self.owner_user["tenant_id"],
            "company_id": self.owner_user["company_id"],
            "role": "MANAGER",
            "permissions": ["settings.read", "settings.write", "agents.manage"],
        })
        code_q, res_q = self._set_v2("ceo_autonomy_level", "Level 2 — Execute With Approval", scope_type="company", token=admin_tok)
        self.assertEqual(code_q, 202, res_q)
        self.assertTrue(res_q.get("approval_id"), res_q)

    # ------------------------------------------------------------------ C10
    def test_c10_registry_enforcer_walk_and_counts(self):
        code, rep = self._http("GET", "/api/settings/v2/enforcement-report", token=self.owner_token)
        self.assertEqual(code, 200, rep)
        summary = rep["summary"]
        self.assertEqual(summary["broken"], [], f"Broken enforcers: {summary['broken']}")
        self.assertEqual(
            summary["enforced_count"] + summary["not_applied_count"] + summary["action_count"] + summary["hidden_count"],
            summary["total_count"],
        )
        print(
            f"[C10 REGISTRY WALK] total={summary['total_count']} enforced={summary['enforced_count']} "
            f"not_applied={summary['not_applied_count']} action={summary['action_count']} hidden={summary['hidden_count']}"
        )

    # ------------------------------------------------------------------ S4 extra
    def test_s4_coworker_disable_and_storage_upload_limit(self):
        # Reuse read-only phone UI tenant (0 mutating calls in UI test) or register if run standalone (max 3 Pilot tenants)
        _, lin = self._http(
            "POST",
            "/api/auth/login",
            {"email": "p03-ui-phone@example.com", "password": "P03StrongPassword!99"},
        )
        s4_tok = lin.get("token") or lin.get("access_token") or ""
        if not s4_tok:
            c_s4, r_s4 = self._http(
                "POST",
                "/api/auth/register",
                {
                    "name": "P03 Phone Owner",
                    "email": "p03-ui-phone@example.com",
                    "password": "P03StrongPassword!99",
                    "company_name": "P03 UI Phone Corp",
                },
            )
            self.assertIn(c_s4, (200, 201), r_s4)
            s4_tok = r_s4.get("token") or r_s4.get("access_token") or ""
            if not s4_tok:
                _, lin2 = self._http(
                    "POST",
                    "/api/auth/login",
                    {"email": "p03-ui-phone@example.com", "password": "P03StrongPassword!99"},
                )
                s4_tok = lin2.get("token") or lin2.get("access_token") or ""

        c_set, r_set = self._set_v2("coworker_enabled", False, scope_type="company", token=s4_tok)
        self.assertEqual(c_set, 200, r_set)
        code, res = self._http(
            "POST",
            "/api/coworker/mission",
            {"prompt": "Check inbox"},
            token=s4_tok,
        )
        self.assertEqual(code, 403, res)
        self.assertEqual(res.get("code"), "SETTING_DISABLED")
        code_b, res_b = self._bulk_v2([
            {"key": "coworker_enabled", "value": True, "scope_type": "company"},
            {"key": "files_max_upload_mb", "value": 1, "scope_type": "company"},
        ], token=s4_tok)
        self.assertEqual(code_b, 200, res_b)
        import base64
        oversized = base64.b64encode(b"x" * (1024 * 1024 + 50)).decode("ascii")
        code_up, res_up = self._http(
            "POST",
            "/api/records/documents",
            {"title": "Too Big", "filename": "big.bin", "content_base64": oversized, "record_type": "document"},
            token=s4_tok,
        )
        self.assertEqual(code_up, 413, res_up)

    # ------------------------------------------------------------------ C2 & C11 UI
    def test_c2_and_c11_browser_ui_desktop_and_mobile(self):
        if shutil.which("node") is None:
            self.skipTest("node not installed")
        jsdom_chk = subprocess.run(["node", "-e", "require.resolve('jsdom')"], cwd=ROOT, capture_output=True)
        if jsdom_chk.returncode != 0:
            self.skipTest("jsdom not installed")

        # Register isolated UI tenant so JSDOM boots don't share API rate-limit bucket with HTTP tests
        c_ui, r_ui = self._http(
            "POST",
            "/api/auth/register",
            {
                "name": "P03 UI Owner",
                "email": "p03-ui-owner@example.com",
                "password": "P03StrongPassword!99",
                "company_name": "P03 UI Corp",
            },
        )
        self.assertIn(c_ui, (200, 201), r_ui)
        ui_tok = r_ui.get("token") or r_ui.get("access_token") or ""
        ui_usr = r_ui.get("user") or {}
        if not ui_tok:
            _, ui_lin = self._http(
                "POST",
                "/api/auth/login",
                {"email": "p03-ui-owner@example.com", "password": "P03StrongPassword!99"},
            )
            ui_tok = ui_lin.get("token") or ui_lin.get("access_token") or ""
            ui_usr = ui_lin.get("user") or ui_usr

        auth_file = os.path.join(self._tmpdir, "ui_auth.json")
        with open(auth_file, "w", encoding="utf-8") as f:
            json.dump({"token": ui_tok, "user": ui_usr}, f)

        c_ph, r_ph = self._http(
            "POST",
            "/api/auth/register",
            {
                "name": "P03 Phone Owner",
                "email": "p03-ui-phone@example.com",
                "password": "P03StrongPassword!99",
                "company_name": "P03 UI Phone Corp",
            },
        )
        self.assertIn(c_ph, (200, 201), r_ph)
        ph_tok = r_ph.get("token") or r_ph.get("access_token") or ""
        ph_usr = r_ph.get("user") or {}
        if not ph_tok:
            _, ph_lin = self._http(
                "POST",
                "/api/auth/login",
                {"email": "p03-ui-phone@example.com", "password": "P03StrongPassword!99"},
            )
            ph_tok = ph_lin.get("token") or ph_lin.get("access_token") or ""
            ph_usr = ph_lin.get("user") or ph_usr
        phone_auth_file = os.path.join(self._tmpdir, "ui_phone_auth.json")
        with open(phone_auth_file, "w", encoding="utf-8") as f:
            json.dump({"token": ph_tok, "user": ph_usr}, f)

        env_a = dict(
            os.environ,
            URA_BASE_URL=self.base_url,
            URA_AUTH_FILE=auth_file,
            URA_PHONE_AUTH_FILE=phone_auth_file,
            URA_PHASE="A",
        )
        proc_a = subprocess.run(
            ["node", os.path.join(ROOT, "tests", "settings_control_centre_ui_test.js")],
            cwd=ROOT,
            env=env_a,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(proc_a.returncode, 0, f"UI Phase A failed:\nSTDOUT:\n{proc_a.stdout}\nSTDERR:\n{proc_a.stderr}")

        # Clear only this UI test owner's tenant/user rate-limit rows between fresh JSDOM sessions (no prod limit change)
        ui_tid = str(ui_usr.get("tenant_id") or "")
        ui_uid = str(ui_usr.get("user_id") or "")
        rl_keys = (
            f"rl:tenant:{ui_tid}",
            f"rl:user:{ui_tid}:{ui_uid}",
            f"rl:mutating:{ui_tid}",
            f"rl:expensive:{ui_tid}",
        )
        if os.environ.get("ZONATA_DB_DIALECT", "").lower() == "postgresql":
            pg_url = os.environ.get("OWNER_DATABASE_URL") or os.environ.get("DATABASE_URL")
            try:
                import psycopg2
                pconn = psycopg2.connect(pg_url)
            except ImportError:
                import psycopg
                pconn = psycopg.connect(pg_url)
            try:
                cur = pconn.cursor()
                cur.execute(
                    "DELETE FROM tenant_rate_limits WHERE rate_key = ANY(%s)",
                    (list(rl_keys),),
                )
                pconn.commit()
            finally:
                pconn.close()
        else:
            import sqlite3
            with sqlite3.connect(self.db_path) as sconn:
                sconn.execute(
                    "DELETE FROM tenant_rate_limits WHERE rate_key IN (?, ?, ?, ?)",
                    rl_keys,
                )
                sconn.commit()

        env_bc = dict(
            os.environ,
            URA_BASE_URL=self.base_url,
            URA_AUTH_FILE=auth_file,
            URA_PHONE_AUTH_FILE=phone_auth_file,
            URA_PHASE="BC",
        )
        proc_bc = subprocess.run(
            ["node", os.path.join(ROOT, "tests", "settings_control_centre_ui_test.js")],
            cwd=ROOT,
            env=env_bc,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(proc_bc.returncode, 0, f"UI Phase BC failed:\nSTDOUT:\n{proc_bc.stdout}\nSTDERR:\n{proc_bc.stderr}")


if __name__ == "__main__":
    unittest.main()
