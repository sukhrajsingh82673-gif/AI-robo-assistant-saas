"""Prompt 04 Acceptance Tests — LLM Gateway (Real HTTP, failing-first then passing).

Verifies D1 through D9 + L1–L6 invariants against a live ``api_server.py``
process on isolated SQLite + a local OpenRouter-compatible HTTP stub on
``127.0.0.1`` (no fake fallbacks, no hardcoded live internet dependency):
  - D1: Unconfigured state -> NOT_CONFIGURED; CEO says no model is reachable
  - D2: Catalogue sync against recorded OpenRouter fixture -> stores pricing,
        supported_parameters, source_url, checked_on; vanished model -> RETIRED
  - D3: Free-only guard property check across mixed fallback chains
  - D4: Upstream HTTP 429 -> Retry-After + jitter backoff -> FREE_QUOTA_EXHAUSTED
        with reset_at=None (never invented)
  - D5: Per-API-key 20 RPM token bucket -> 25 calls: 20 sent, 5 QUEUED & drained
        via /internal/tick
  - D6: REAL tenant + free/non-confidential model -> 403 DATA_CLASS_POLICY_BLOCKED
        naming ai_tenant_data_class AND recorded to EvidenceLedger
  - D7: Settings change of ai_model_summarising, L6 thinking budget ledger
        tracking, L3 golden-set evals & typed output repair/failure
  - D8: Test connection with bad API key -> ok=False, secret key never echoed
  - D9: Single routing authority (core.ports.llm.llm_gateway + core.llm_runtime)
        with retired modules listed and unimported by active core/api modules
"""

from __future__ import annotations

import json
import os
import random
import re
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
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

INTERNAL_TICK_TOKEN = "p04-internal-tick-token-0123456789abcdef"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(base_url: str, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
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


class _MockOpenRouterHandler(BaseHTTPRequestHandler):
    """Programmable local OpenRouter API stub for real HTTP tests."""

    lock = threading.Lock()
    models_fixture: list = []
    recorded_chats: list = []
    mode: str = "ok"  # "ok" | "always_429" | "bad_key_echo" | "malformed_once_then_valid" | "always_malformed"
    malformed_calls: int = 0
    retry_after_header: str = "0"

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            with self.lock:
                payload = {"data": list(self.__class__.models_fixture)}
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path.endswith("/key"):
            raw = json.dumps({
                "data": {
                    "label": "test-free-key",
                    "free_model_daily_requests": {"limit": 50, "remaining": 48},
                }
            }).encode("utf-8")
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
        auth_hdr = str(self.headers.get("Authorization") or "")
        headers_lower = {k.lower(): v for k, v in self.headers.items()}
        with self.lock:
            self.__class__.recorded_chats.append({
                "path": self.path,
                "headers": headers_lower,
                "body": body,
            })
            cur_mode = self.__class__.mode
            ra_hdr = self.__class__.retry_after_header

        if cur_mode == "always_429":
            err = {"error": {"message": "Rate limit exceeded for free variant", "code": 429}}
            raw = json.dumps(err).encode("utf-8")
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            if ra_hdr:
                self.send_header("Retry-After", ra_hdr)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if cur_mode == "bad_key_echo":
            # Deliberately try to echo Bearer token back from upstream error so D8 proves redaction!
            leaked_token = auth_hdr.replace("Bearer ", "").strip()
            err = {"error": {"message": f"Invalid credentials: {leaked_token}", "code": 401}}
            raw = json.dumps(err).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        model = body.get("model") or "meta-llama/llama-3.3-70b-instruct:free"
        max_tok = int(body.get("max_tokens") or 64)
        msgs = body.get("messages") or []
        user_txt = str(msgs[-1].get("content") or "") if msgs else ""

        content = f"OK[{model}]: {user_txt[:60]}"
        with self.lock:
            if cur_mode == "malformed_once_then_valid":
                self.__class__.malformed_calls += 1
                if self.__class__.malformed_calls == 1:
                    content = "NOT VALID JSON AT ALL {"
                else:
                    content = json.dumps({"summary": "Valid repaired JSON", "confidence": 0.92})
            elif cur_mode == "always_malformed":
                content = "BROKEN OUTPUT ALWAYS"

        reasoning_toks = 22 if ("reasoning" in str(model) or "r1" in str(model) or body.get("reasoning")) else 0
        reply = {
            "id": f"or_cmpl_{int(time.time() * 1000)}",
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 14,
                "completion_tokens": min(max_tok, 12),
                "total_tokens": 14 + min(max_tok, 12),
                "completion_tokens_details": {"reasoning_tokens": reasoning_toks},
            },
        }
        raw = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("x-ratelimit-remaining-requests", "19")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


INITIAL_FIXTURE = [
    {
        "id": "openrouter/free",
        "name": "Free Models Router",
        "context_length": 200000,
        "pricing": {"prompt": "0", "completion": "0"},
        "supported_parameters": ["tools", "tool_choice", "response_format", "structured_outputs"],
        "architecture": {"modality": "text->text", "input_modalities": ["text"], "output_modalities": ["text"]},
    },
    {
        "id": "meta-llama/llama-3.3-70b-instruct:free",
        "name": "Llama 3.3 70B Instruct (free)",
        "context_length": 131072,
        "pricing": {"prompt": "0", "completion": "0"},
        "supported_parameters": ["tools", "tool_choice", "response_format", "structured_outputs"],
        "architecture": {"modality": "text->text", "input_modalities": ["text"], "output_modalities": ["text"]},
    },
    {
        "id": "deepseek/deepseek-r1:free",
        "name": "DeepSeek R1 (free)",
        "context_length": 65536,
        "pricing": {"prompt": "0", "completion": "0"},
        "supported_parameters": ["reasoning", "include_reasoning", "tools"],
        "architecture": {"modality": "text->text", "input_modalities": ["text"], "output_modalities": ["text"]},
    },
    {
        "id": "qwen/qwen2.5-vl-32b-instruct:free",
        "name": "Qwen 2.5 VL 32B (free)",
        "context_length": 32768,
        "pricing": {"prompt": "0", "completion": "0"},
        "supported_parameters": ["tools", "response_format"],
        "architecture": {"modality": "text+image->text", "input_modalities": ["text", "image"], "output_modalities": ["text"]},
    },
    {
        "id": "google/gemini-2.0-flash-lite-001",
        "name": "Gemini 2.0 Flash Lite (paid)",
        "context_length": 1048576,
        "pricing": {"prompt": "0.000000075", "completion": "0.0000003"},
        "supported_parameters": ["tools", "response_format"],
        "architecture": {"modality": "text->text", "input_modalities": ["text"], "output_modalities": ["text"]},
    },
]


class TestPrompt04LLMGatewayHTTP(unittest.TestCase):
    _proc = None
    _tmpdir = None
    _mock_srv = None
    base_url = ""
    mock_base_url = ""
    db_path = ""
    owner_token = ""
    owner_user = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.mkdtemp(prefix="p04_llm_gw_")
        cls.db_path = os.path.join(cls._tmpdir, "p04.db")
        cls.log_path = os.path.join(cls._tmpdir, "api_server.log")

        _MockOpenRouterHandler.models_fixture = list(INITIAL_FIXTURE)
        _MockOpenRouterHandler.recorded_chats = []
        _MockOpenRouterHandler.mode = "ok"
        _MockOpenRouterHandler.retry_after_header = "0"

        mock_port = _free_port()
        cls._mock_srv = ThreadingHTTPServer(("127.0.0.1", mock_port), _MockOpenRouterHandler)
        threading.Thread(target=cls._mock_srv.serve_forever, daemon=True).start()
        cls.mock_base_url = f"http://127.0.0.1:{mock_port}/api/v1"

        port = _free_port()
        cls.base_url = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        secret = "p04_staging_ephemeral_test_key_0123456789abcdef"
        env.update({
            "ZONATA_DB_PATH": cls.db_path,
            "DB_PATH": cls.db_path,
            "ZONATA_SETTINGS_PATH": os.path.join(cls._tmpdir, "legacy_settings.json"),
            "ZONATA_SETTINGS_MASTER_KEY": "ef" * 32,
            "ZONATA_AUTH_SECRET": secret,
            "ZONATA_BOOTSTRAP_ALLOW": "1",
            "ZONATA_AUTO_SEED_DEMO": "0",
            "APP_ENV": "staging",
            "INTERNAL_TICK_TOKEN": INTERNAL_TICK_TOKEN,
            "PYTHONUNBUFFERED": "1",
        })
        for k in (
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "GROQ_API_KEY",
            "OPENROUTER_API_KEY",
        ):
            env.pop(k, None)

        cls._log_handle = open(cls.log_path, "w", encoding="utf-8")
        cls._proc = subprocess.Popen(
            [sys.executable, str(Path(ROOT) / "api_server.py"), str(port)],
            cwd=ROOT,
            env=env,
            stdout=cls._log_handle,
            stderr=subprocess.STDOUT,
        )
        _wait_health(cls.base_url, cls._proc)

        code, reg = cls._http(
            "POST",
            "/api/auth/register",
            {
                "name": "P04 Gateway Owner",
                "email": "p04-owner@example.com",
                "password": "P04StrongPassword!99",
                "company_name": "P04 LLM Co",
            },
        )
        assert code in (200, 201), f"Owner register failed ({code}): {reg}"
        tok = reg.get("token") or reg.get("access_token") or ""
        usr = reg.get("user") or {}
        if not tok:
            lc, lbody = cls._http(
                "POST",
                "/api/auth/login",
                {"email": "p04-owner@example.com", "password": "P04StrongPassword!99"},
            )
            assert lc == 200, lbody
            tok = lbody.get("token") or lbody.get("access_token") or ""
            usr = lbody.get("user") or usr
        cls.owner_token = tok
        cls.owner_user = usr

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._proc is not None:
            cls._proc.terminate()
            try:
                cls._proc.wait(timeout=8)
            except Exception:
                cls._proc.kill()
        if hasattr(cls, "_log_handle") and cls._log_handle:
            cls._log_handle.close()
        if cls._mock_srv is not None:
            cls._mock_srv.shutdown()
            cls._mock_srv.server_close()
        if cls._tmpdir:
            import shutil
            shutil.rmtree(cls._tmpdir, ignore_errors=True)

    @classmethod
    def _http(cls, method: str, path: str, body=None, token: str = "", extra_headers: dict = None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if extra_headers:
            headers.update(extra_headers)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(cls.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace")
            try:
                return err.code, json.loads(raw)
            except Exception:
                return err.code, {"raw": raw}

    def _set_bulk(self, changes, token=None):
        return self._http(
            "POST",
            "/api/settings/v2/values/bulk",
            {"changes": changes, "reason": "Prompt 04 test setup"},
            token=token or self.owner_token,
        )

    def _configure_openrouter(self, token=None, key="sk-or-v1-p04-valid-free-test-key-0001"):
        tok = token or self.owner_token
        c_sec, r_sec = self._http(
            "POST",
            "/api/settings/v2/secrets",
            {"name": "ai_openrouter_api_key", "value": key, "scope_type": "company", "reason": "P04 OpenRouter key"},
            token=tok,
        )
        self.assertEqual(c_sec, 200, r_sec)
        c_b, r_b = self._set_bulk([
            {"key": "ai_openrouter_enabled", "value": True, "scope_type": "company"},
            {"key": "ai_openrouter_base_url", "value": self.mock_base_url, "scope_type": "company"},
            {"key": "ai_primary_provider", "value": "OpenRouter (free models)", "scope_type": "company"},
            {"key": "llm_provider", "value": "openrouter_free", "scope_type": "company"},
            {"key": "llm_model", "value": "meta-llama/llama-3.3-70b-instruct:free", "scope_type": "company"},
            {"key": "ai_model_cost_mode", "value": "free_only", "scope_type": "company"},
            {"key": "ai_tenant_data_class", "value": "TEST", "scope_type": "company"},
            {"key": "ai_openrouter_http_referer", "value": "https://zonata.test", "scope_type": "company"},
            {"key": "ai_openrouter_x_title", "value": "ZONATA-Test", "scope_type": "company"},
        ], token=tok)
        self.assertEqual(c_b, 200, r_b)

    # ------------------------------------------------------------------ D1 (runs first alphabetically!)
    def test_01_d1_unconfigured_key_returns_not_configured_and_ceo_reports_unreachable(self):
        c_st, st = self._http("GET", "/api/llm/status", token=self.owner_token)
        self.assertEqual(c_st, 200, st)
        self.assertEqual(st.get("status"), "NOT_CONFIGURED", st)

        c_t, t_res = self._http("POST", "/api/llm/test", {"one_token": True}, token=self.owner_token)
        self.assertEqual(t_res.get("ok"), False, t_res)
        self.assertIn("NOT_CONFIGURED", f"{t_res.get('code')} {t_res.get('error')}", t_res)

        c_ceo, ceo_res = self._http(
            "POST",
            "/api/ceo/chat",
            {"message": "Summarize our current status"},
            token=self.owner_token,
        )
        self.assertEqual(c_ceo, 200, ceo_res)
        self.assertFalse(ceo_res.get("success", True), ceo_res)
        self.assertEqual(ceo_res.get("command_type"), "MODEL_UNAVAILABLE", ceo_res)
        self.assertIn("No language model is currently reachable", ceo_res.get("ceo_response", ""), ceo_res)

    # ------------------------------------------------------------------ D2 + L2
    def test_02_d2_catalogue_sync_stores_metadata_and_retires_removed_model(self):
        self._configure_openrouter()
        _MockOpenRouterHandler.models_fixture = list(INITIAL_FIXTURE)

        c_sync, s_res = self._http(
            "POST",
            "/api/llm/catalogue/sync",
            {"provider": "openrouter", "base_url": self.mock_base_url},
            token=self.owner_token,
        )
        self.assertEqual(c_sync, 200, s_res)
        self.assertGreaterEqual(s_res.get("synced_count", 0), 5, s_res)

        c_cat, cat = self._http("GET", "/api/llm/catalogue?provider=openrouter", token=self.owner_token)
        self.assertEqual(c_cat, 200, cat)
        by_id = {m["model_id"]: m for m in cat.get("models", [])}
        self.assertIn("deepseek/deepseek-r1:free", by_id)
        r1 = by_id["deepseek/deepseek-r1:free"]
        self.assertEqual(r1.get("status"), "ACTIVE")
        self.assertEqual(r1.get("context_length"), 65536)
        self.assertEqual(float(r1.get("prompt_price_per_m", -1)), 0.0)
        self.assertTrue(r1.get("source_url"))
        self.assertRegex(str(r1.get("checked_on", "")), r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("reasoning", r1.get("supported_parameters", []))

        # Second sync drops qwen/qwen2.5-vl-32b-instruct:free -> must become RETIRED!
        _MockOpenRouterHandler.models_fixture = [
            m for m in INITIAL_FIXTURE if m["id"] != "qwen/qwen2.5-vl-32b-instruct:free"
        ]
        c_sync2, s_res2 = self._http(
            "POST",
            "/api/llm/catalogue/sync",
            {"provider": "openrouter", "base_url": self.mock_base_url},
            token=self.owner_token,
        )
        self.assertEqual(c_sync2, 200, s_res2)
        self.assertIn("qwen/qwen2.5-vl-32b-instruct:free", s_res2.get("retired_models", []))

        c_cat2, cat2 = self._http("GET", "/api/llm/catalogue?provider=openrouter&include_retired=1", token=self.owner_token)
        self.assertEqual(c_cat2, 200, cat2)
        by_id2 = {m["model_id"]: m for m in cat2.get("models", [])}
        self.assertEqual(by_id2["qwen/qwen2.5-vl-32b-instruct:free"]["status"], "RETIRED")
        _MockOpenRouterHandler.models_fixture = list(INITIAL_FIXTURE)

    # ------------------------------------------------------------------ D3 + L1.4
    def test_03_d3_free_only_guard_property_across_many_fallback_lists(self):
        from core.llm_runtime import filter_free_only_models, is_openrouter_free_model_id

        rng = random.Random(20261216)
        free_pool = [
            "openrouter/free",
            "meta-llama/llama-3.3-70b-instruct:free",
            "deepseek/deepseek-r1:free",
            "google/gemma-3-27b-it:free",
            "qwen/qwen-2.5-72b-instruct:free",
        ]
        paid_pool = [
            "openai/gpt-4o",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.7-sonnet",
            "google/gemini-2.5-pro",
            "meta-llama/llama-3.3-70b-instruct",
            "deepseek/deepseek-chat",
            "mistralai/mistral-large:nitro",
        ]
        for _ in range(100):
            mixed = rng.sample(free_pool, rng.randint(0, len(free_pool))) + rng.sample(
                paid_pool, rng.randint(1, len(paid_pool))
            )
            rng.shuffle(mixed)
            filtered = filter_free_only_models(mixed, provider="openrouter_free")
            for mid in filtered:
                self.assertTrue(
                    is_openrouter_free_model_id(mid),
                    f"Paid model slipped through free-only filter: {mid} from {mixed}",
                )
            for paid in paid_pool:
                self.assertNotIn(paid, filtered)

        # Also prove via live HTTP: putting paid fallback chain + paid override is blocked when free_only=true
        self._configure_openrouter()
        c_fb, r_fb = self._set_bulk([
            {"key": "ai_model_cost_mode", "value": "free_only", "scope_type": "company"},
            {"key": "ai_fallback_summarising", "value": "openai/gpt-4o, meta-llama/llama-3.3-70b-instruct:free", "scope_type": "company"},
        ])
        self.assertEqual(c_fb, 200, r_fb)
        c_paid, res_paid = self._http(
            "POST",
            "/api/llm/chat",
            {
                "messages": [{"role": "user", "content": "Try paid"}],
                "model_override": "openai/gpt-4o",
                "task_class": "summarising",
            },
            token=self.owner_token,
        )
        self.assertEqual(c_paid, 403, res_paid)
        self.assertEqual(res_paid.get("code"), "FREE_ONLY_POLICY_BLOCKED", res_paid)

    # ------------------------------------------------------------------ D4 + L1.3
    def test_04_d4_simulated_429_backoff_and_free_quota_exhausted_no_invented_reset(self):
        self._configure_openrouter()
        _MockOpenRouterHandler.mode = "always_429"
        _MockOpenRouterHandler.retry_after_header = ""  # Deliberately omit Retry-After to prove reset_at is NOT invented
        try:
            c_429, res_429 = self._http(
                "POST",
                "/api/llm/chat",
                {
                    "messages": [{"role": "user", "content": "Trigger upstream 429 test"}],
                    "task_class": "chat",
                },
                token=self.owner_token,
            )
            self.assertEqual(c_429, 429, res_429)
            self.assertEqual(res_429.get("code"), "FREE_QUOTA_EXHAUSTED", res_429)
            self.assertIsNone(res_429.get("reset_at"), f"reset_at must not be invented: {res_429}")
            self.assertIn("429", str(res_429.get("error") or ""), res_429)
        finally:
            _MockOpenRouterHandler.mode = "ok"
            _MockOpenRouterHandler.retry_after_header = "0"

    # ------------------------------------------------------------------ D6 + L4
    def test_05_d6_real_tenant_free_model_refused_and_logged_to_evidence_ledger(self):
        self._configure_openrouter()
        c_dc, r_dc = self._set_bulk([
            {"key": "ai_tenant_data_class", "value": "REAL", "scope_type": "company"},
        ])
        self.assertEqual(c_dc, 200, r_dc)

        c_blk, res_blk = self._http(
            "POST",
            "/api/llm/chat",
            {
                "messages": [{"role": "user", "content": "Process real payroll ledger"}],
                "task_class": "chat",
            },
            token=self.owner_token,
        )
        self.assertEqual(c_blk, 403, res_blk)
        self.assertEqual(res_blk.get("code"), "DATA_CLASS_POLICY_BLOCKED", res_blk)
        self.assertIn("ai_tenant_data_class", str(res_blk.get("error") or ""), res_blk)

        c_ev, ev = self._http("GET", "/api/evidence?limit=20", token=self.owner_token)
        self.assertEqual(c_ev, 200, ev)
        records = ev.get("records") or ev.get("evidence") or []
        matching = [
            r for r in records
            if "DATA_CLASS" in str(r.get("action_type", "")) or "ai_tenant_data_class" in json.dumps(r)
        ]
        self.assertTrue(matching, f"Firewall refusal missing from EvidenceLedger: {ev}")

        # Restore TEST mode cleanly
        self._set_bulk([{"key": "ai_tenant_data_class", "value": "TEST", "scope_type": "company"}])

    # ------------------------------------------------------------------ D7 + L3 + L6
    def test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output(self):
        self._configure_openrouter()
        _MockOpenRouterHandler.recorded_chats = []

        # D7: Change ai_model_summarising and prove ledger + stub header record exact model & OpenRouter headers
        chosen_model = "deepseek/deepseek-r1:free"
        c_s, r_s = self._set_bulk([
            {"key": "ai_model_summarising", "value": chosen_model, "scope_type": "company"},
            {"key": "ai_thinking_budget_planning", "value": 1024, "scope_type": "company"},
        ])
        self.assertEqual(c_s, 200, r_s)

        c_chat, res_chat = self._http(
            "POST",
            "/api/llm/chat",
            {
                "messages": [{"role": "user", "content": "Summarise Q3 notes"}],
                "task_class": "summarising",
            },
            token=self.owner_token,
        )
        self.assertEqual(c_chat, 200, res_chat)
        self.assertEqual(res_chat.get("model"), chosen_model, res_chat)
        self.assertTrue(_MockOpenRouterHandler.recorded_chats)
        last_req = _MockOpenRouterHandler.recorded_chats[-1]
        self.assertEqual(last_req["body"].get("model"), chosen_model)
        self.assertEqual(last_req["headers"].get("http-referer"), "https://zonata.test")
        self.assertEqual(last_req["headers"].get("x-title"), "ZONATA-Test")

        # L6: Planning request with reasoning-capable model executes plan->act->self-critique->verify & logs thinking_tokens
        _MockOpenRouterHandler.recorded_chats = []
        self._set_bulk([{"key": "ai_model_planning", "value": "deepseek/deepseek-r1:free", "scope_type": "company"}])
        c_plan, res_plan = self._http(
            "POST",
            "/api/llm/chat",
            {
                "messages": [{"role": "user", "content": "Plan weekly launch checklist"}],
                "task_class": "planning",
            },
            token=self.owner_token,
        )
        self.assertEqual(c_plan, 200, res_plan)
        self.assertGreater(res_plan.get("thinking_tokens", 0), 0, res_plan)
        self.assertTrue(res_plan.get("thinking_stages"), res_plan)

        # Ledger proves both chosen summarising model and non-zero thinking_tokens
        c_u, u_res = self._http("GET", "/api/llm/usage?limit=20", token=self.owner_token)
        self.assertEqual(c_u, 200, u_res)
        entries = u_res.get("entries", [])
        self.assertTrue(any(e.get("task_class") == "summarising" and e.get("model") == chosen_model for e in entries), entries)
        self.assertTrue(any(e.get("task_class") == "planning" and int(e.get("thinking_tokens") or 0) > 0 for e in entries), entries)

        # L3: Golden-set evaluation store + recommendation ("not_evaluated" before running)
        c_ev0, ev0 = self._http("GET", "/api/llm/evaluations?task_class=extraction", token=self.owner_token)
        self.assertEqual(c_ev0, 200, ev0)
        self.assertEqual(ev0.get("status"), "not_evaluated", ev0)

        c_ev1, ev1 = self._http(
            "POST",
            "/api/llm/evaluate",
            {
                "task_class": "extraction",
                "models": ["meta-llama/llama-3.3-70b-instruct:free", "openrouter/free"],
            },
            token=self.owner_token,
        )
        self.assertEqual(c_ev1, 200, ev1)
        self.assertGreaterEqual(len(ev1.get("scores", [])), 2, ev1)
        self.assertTrue(ev1.get("recommended_model"), ev1)

        # L3: Typed output repair once then fail visibly (over real HTTP)
        _MockOpenRouterHandler.mode = "malformed_once_then_valid"
        _MockOpenRouterHandler.malformed_calls = 0
        try:
            c_s1, res_s1 = self._http(
                "POST",
                "/api/llm/chat",
                {
                    "messages": [{"role": "user", "content": "Extract JSON summary"}],
                    "task_class": "extraction",
                    "structured_fields": {"summary": "str", "confidence": "float"},
                },
                token=self.owner_token,
            )
            self.assertEqual(c_s1, 200, res_s1)
            self.assertEqual(res_s1["parsed"]["summary"], "Valid repaired JSON")
            self.assertEqual(_MockOpenRouterHandler.malformed_calls, 2)
        finally:
            _MockOpenRouterHandler.mode = "ok"

        _MockOpenRouterHandler.mode = "always_malformed"
        try:
            c_s2, res_s2 = self._http(
                "POST",
                "/api/llm/chat",
                {
                    "messages": [{"role": "user", "content": "Extract JSON summary 2"}],
                    "task_class": "extraction",
                    "structured_fields": {"summary": "str", "confidence": "float"},
                },
                token=self.owner_token,
            )
            self.assertEqual(c_s2, 422, res_s2)
            self.assertEqual(res_s2.get("code"), "TYPED_OUTPUT_VALIDATION_FAILED", res_s2)
        finally:
            _MockOpenRouterHandler.mode = "ok"

    # ------------------------------------------------------------------ D8
    def test_07_d8_test_connection_bad_key_fails_clearly_and_never_echoes_secret(self):
        bad_secret = "sk-or-v1-superbadsecret998877665544332211"
        self._configure_openrouter(key=bad_secret)
        _MockOpenRouterHandler.mode = "bad_key_echo"
        try:
            c_t, t_res = self._http("POST", "/api/llm/test", {"one_token": True}, token=self.owner_token)
            self.assertEqual(t_res.get("ok"), False, t_res)
            blob = json.dumps(t_res)
            self.assertNotIn(bad_secret, blob, "API key MUST NEVER be echoed in /api/llm/test response!")
            self.assertNotIn("998877665544332211", blob, "Raw key suffix leaked!")
            server_log = Path(self.log_path).read_text(encoding="utf-8", errors="replace")
            self.assertNotIn(bad_secret, server_log, "API key leaked into server log!")
        finally:
            _MockOpenRouterHandler.mode = "ok"

    # ------------------------------------------------------------------ D5 + /internal/tick (Tenant #2)
    def test_08_d5_rate_limiter_25_requests_20_sent_5_queued_and_drained_by_tick(self):
        c_reg, r_reg = self._http(
            "POST",
            "/api/auth/register",
            {
                "name": "P04 D5 Owner",
                "email": "p04-d5-owner@example.com",
                "password": "P04StrongPassword!99",
                "company_name": "P04 Rate Co",
            },
        )
        self.assertIn(c_reg, (200, 201), r_reg)
        d5_tok = r_reg.get("token") or r_reg.get("access_token") or ""
        if not d5_tok:
            _, lin = self._http(
                "POST",
                "/api/auth/login",
                {"email": "p04-d5-owner@example.com", "password": "P04StrongPassword!99"},
            )
            d5_tok = lin.get("token") or lin.get("access_token") or ""

        # Use a dedicated OpenRouter key for D5 so RPM bucket starts at 0/20
        self._configure_openrouter(token=d5_tok, key="sk-or-v1-p04-ratelimit-bucket-key-20rpm")
        _MockOpenRouterHandler.recorded_chats = []

        sent = 0
        queued = 0
        for i in range(25):
            code, res = self._http(
                "POST",
                "/api/llm/chat",
                {
                    "messages": [{"role": "user", "content": f"Background task #{i}"}],
                    "task_class": "chat",
                    "allow_queue": True,
                },
                token=d5_tok,
            )
            if code == 200 and res.get("queued") is not True:
                sent += 1
            elif code == 202 and res.get("queued") is True and res.get("status") == "QUEUED":
                queued += 1
            else:
                self.fail(f"Unexpected response at request #{i}: {code} {res}")

        self.assertEqual(sent, 20, f"Expected 20 sent in minute bucket, got {sent}")
        self.assertEqual(queued, 5, f"Expected 5 queued in minute bucket, got {queued}")

        # Verify queued jobs exist in /api/llm/queue and drain via /internal/tick once window opens
        c_q, q_res = self._http("GET", "/api/llm/queue", token=d5_tok)
        self.assertEqual(c_q, 200, q_res)
        self.assertEqual(len([x for x in q_res.get("items", []) if x["status"] == "QUEUED"]), 5)

        # Reset the test RPM bucket timestamp slightly via API/DB or wait 1s test window;
        # Advance stored window_start in SQLite by 65s to avoid sleeping 60s in tests, then call /internal/tick!
        import sqlite3
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE llm_rate_limit_windows SET rpm_window_start = rpm_window_start - 65.0")
            conn.execute("UPDATE llm_deferred_queue SET not_before = not_before - 65.0")
            conn.commit()

        c_tick, tick_res = self._http(
            "POST",
            "/internal/tick",
            {},
            extra_headers={"X-Internal-Tick-Token": INTERNAL_TICK_TOKEN},
        )
        self.assertEqual(c_tick, 200, tick_res)
        self.assertGreaterEqual(tick_res.get("llm_queue_drained", 0), 5, tick_res)

        c_q2, q_res2 = self._http("GET", "/api/llm/queue", token=d5_tok)
        self.assertEqual(c_q2, 200, q_res2)
        self.assertEqual(len([x for x in q_res2.get("items", []) if x["status"] == "COMPLETED"]), 5)

    # ------------------------------------------------------------------ D9
    def test_09_d9_single_routing_authority_and_no_active_imports_of_retired_routers(self):
        c_ra, ra = self._http("GET", "/api/llm/routing-authority", token=self.owner_token)
        self.assertEqual(c_ra, 200, ra)
        self.assertEqual(ra.get("authority"), "core.ports.llm.llm_gateway")
        retired = set(ra.get("retired_routers", []))
        expected_retired = {
            "core.model_gateway",
            "core.model_gateway_v4",
            "core.model_router_v6",
            "core.cognitive_model_router",
        }
        self.assertTrue(expected_retired.issubset(retired), ra)

        # Verify zero non-retired files in core/ or api_server.py import any retired router
        retired_mod_paths = {
            Path(ROOT) / "core" / "model_gateway.py",
            Path(ROOT) / "core" / "model_gateway_v4.py",
            Path(ROOT) / "core" / "model_router_v6.py",
            Path(ROOT) / "core" / "cognitive_model_router.py",
        }
        offenders = []
        pattern = re.compile(r"\b(model_gateway|model_gateway_v4|model_router_v6|cognitive_model_router)\b")
        scan_files = [Path(ROOT) / "api_server.py"] + list((Path(ROOT) / "core").rglob("*.py"))
        for fpath in scan_files:
            if fpath in retired_mod_paths:
                continue
            txt = fpath.read_text(encoding="utf-8", errors="ignore")
            for lineno, line in enumerate(txt.splitlines(), 1):
                if ("import " in line) and pattern.search(line) and "importlib" not in line and not line.lstrip().startswith("#"):
                    offenders.append(f"{fpath.relative_to(ROOT)}:{lineno}: {line.strip()}")
        self.assertEqual(offenders, [], f"Active runtime still imports retired routers: {offenders}")


if __name__ == "__main__":
    unittest.main()
