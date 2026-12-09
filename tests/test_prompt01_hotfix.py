"""Prompt 01 Hotfix Acceptance Suite (A1-A5, A7, A9).

Tests call the real running HTTP server (ThreadedHTTPServer + RoboAssistantRequestHandler)
against an isolated temporary SQLite database. Never mocks HTTP responses.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
import zipfile
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.db import configure_isolated_test_db, db


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http(
    base: str,
    method: str,
    path: str,
    payload=None,
    headers=None,
):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            body = json.loads(raw.decode("utf-8")) if "application/json" in ctype else raw
            return resp.status, dict(resp.headers), body
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = raw
        return exc.code, dict(exc.headers), body


MENU_GET_ENDPOINTS = [
    "/api/auth/me",
    "/api/auth/environment",
    "/api/auth/two-step/status",
    "/api/companies",
    "/api/v1/companies",
    "/api/v1/companies/sources/catalogue",
    "/api/overview/snapshot?period=30d",
    "/api/owner/cash",
    "/api/owner/decisions",
    "/api/owner/autonomy",
    "/api/records",
    "/api/records/tree",
    "/api/files",
    "/api/approvals",
    "/api/employees",
    "/api/crm/customers",
    "/api/crm/deals",
    "/api/finance/expenses",
    "/api/portfolio",
    "/api/connections",
    "/api/connectors",
    "/api/connectors/status",
    "/api/models",
    "/api/llm/status",
    "/api/tools",
    "/api/plugins",
    "/api/schedules",
    "/api/settings/effective",
    "/api/settings/audit?limit=3",
    "/api/integrations/marketplace",
    "/api/coworker/approvals",
    "/api/coworker/artifacts",
    "/api/coworker/dashboard",
    "/api/coworker/missions",
    "/api/coworker/nodes",
    "/api/coworker/reality-matrix",
    "/api/coworker/recovery/events",
    "/api/agent-factory/blueprints",
    "/api/agent-engine/status",
    "/api/agent-engine/skills",
    "/api/agent-engine/teams",
    "/api/agent-engine/plans",
    "/api/agent-engine/heartbeats",
    "/api/workflows",
    "/api/workflows/runs",
    "/api/workflows/approvals?status=PENDING",
    "/api/temporal/metrics",
    "/api/temporal/workflows?limit=50",
    "/api/temporal/queues",
    "/api/temporal/workers",
    "/api/temporal/approvals",
    "/api/temporal/killswitch",
    "/api/mcp/servers",
    "/api/mcp/tools",
    "/api/mcp/resources",
    "/api/mcp/published",
    "/api/mcp/executions?limit=50",
    "/api/mcp/metrics",
    "/api/mcp/killswitch",
    "/api/a2a/agents",
    "/api/a2a/tasks",
    "/api/a2a/approvals",
    "/api/a2a/published",
    "/api/a2a/metrics",
    "/api/browser/sessions?limit=50",
    "/api/browser/executions?limit=50",
    "/api/browser/artifacts?limit=50",
    "/api/browser/approvals?limit=50",
    "/api/browser/metrics",
    "/api/browser/killswitch",
    "/api/openhands/workspaces?limit=50",
    "/api/openhands/executions?limit=50",
    "/api/openhands/artifacts?limit=50",
    "/api/openhands/metrics",
    "/api/openhands/killswitch",
    "/api/nango/capabilities",
    "/api/nango/providers",
    "/api/nango/connections",
    "/api/nango/sync-jobs",
    "/api/nango/metrics",
    "/api/terminal/diagnostics",
    "/api/terminal/host-inspection",
    "/api/pilot/envelope",
    "/api/v8/executive-state",
    "/api/v8/performance",
    "/api/v8/objectives",
    "/api/v8/strategy",
    "/api/v8/priorities",
    "/api/v8/departments",
    "/api/v8/missions",
    "/api/v8/decisions",
    "/api/v8/approvals",
    "/api/v8/resources",
    "/api/v8/risks",
    "/api/v8/opportunities",
    "/api/v8/observations",
    "/api/v8/control-loop/state",
    "/api/v8/reports",
    "/api/v8/gemma/status",
    "/api/v8/gemma/benchmark",
    "/api/v8/ceo/constitution",
    "/api/v8/ceo/kras",
    "/api/v8/ceo/contracts",
    "/api/v8/ceo/learning/ledger",
    "/api/v8/ceo/performance/scorecard",
    "/api/v8/ceo/economic/hierarchy",
    "/api/v8/ceo/capital/allocations",
]


class Prompt01HotfixHttpSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.orig_db = db.db_path
        cls.env_backup = {
            k: os.environ.get(k)
            for k in (
                "INTERNAL_TICK_TOKEN",
                "ZONATA_PROFILE",
                "ZONATA_COMPANY_EXPORT_DIR",
                "ZONATA_SETTINGS_PATH",
                "MAX_DESIGN_PARTNER_ORGS",
                "ZONATA_DEFAULT_MODEL_PROVIDER",
                "ZONATA_DEFAULT_MODEL_NAME",
                "ZONATA_CANARY_MODEL_NAME",
                "OPENAI_API_KEY",
                "ANTHROPIC_API_KEY",
                "GEMINI_API_KEY",
                "GOOGLE_API_KEY",
                "OPENROUTER_API_KEY",
                "OLLAMA_BASE_URL",
                "OLLAMA_HOST",
            )
        }
        configure_isolated_test_db(os.path.join(cls.tmp.name, "prompt01_hotfix.db"))
        os.environ["INTERNAL_TICK_TOKEN"] = "hotfix-tick-token"
        os.environ["ZONATA_PROFILE"] = "free"
        os.environ["ZONATA_COMPANY_EXPORT_DIR"] = os.path.join(cls.tmp.name, "exports")
        os.environ["ZONATA_SETTINGS_PATH"] = os.path.join(cls.tmp.name, "enterprise_settings.json")
        os.environ["MAX_DESIGN_PARTNER_ORGS"] = "50"
        for k in (
            "ZONATA_DEFAULT_MODEL_PROVIDER",
            "ZONATA_DEFAULT_MODEL_NAME",
            "ZONATA_CANARY_MODEL_NAME",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "OPENROUTER_API_KEY",
            "OLLAMA_BASE_URL",
            "OLLAMA_HOST",
        ):
            os.environ.pop(k, None)

        from api_server import RoboAssistantRequestHandler, ThreadedHTTPServer

        cls.port = _free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.server = ThreadedHTTPServer(("127.0.0.1", cls.port), RoboAssistantRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.shutdown()
            cls.server.server_close()
        except Exception:
            pass
        for k, val in cls.env_backup.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val
        if cls.orig_db:
            db.set_db_path(cls.orig_db)
            os.environ["ZONATA_DB_PATH"] = cls.orig_db
        cls.tmp.cleanup()

    def _register_owner(self, label: str = "owner"):
        suffix = uuid.uuid4().hex[:8]
        email = f"{label}_{suffix}@hotfix.test"
        password = f"CorrectHorse!{suffix}"
        status, _, body = _http(
            self.base,
            "POST",
            "/api/auth/register",
            {
                "name": f"Owner {suffix}",
                "email": email,
                "password": password,
                "tenant_name": f"Tenant {suffix}",
            },
        )
        self.assertEqual(status, 201, body)
        return {
            "token": body["token"],
            "headers": {"Authorization": f"Bearer {body['token']}"},
            "user": body["user"],
            "tenant": body["tenant"],
            "email": email,
            "password": password,
        }

    def _create_company(self, headers: dict, name: str):
        g_status, _, g_body = _http(self.base, "GET", "/api/v1/companies", headers=headers)
        if g_status == 200 and isinstance(g_body, dict):
            items = g_body.get("companies") or []
            if items:
                return items[0]
        status, _, body = _http(
            self.base,
            "POST",
            "/api/v1/companies",
            {
                "type": "NEW",
                "name": name,
                "title": "Hospitality operations studio",
                "description": "Manages multi-property hospitality operations and compliance.",
                "owner": {"name": "Owner", "email": "owner@hotfix.test", "role": "Founder"},
                "country": "IN",
                "industry": "Hospitality",
            },
            headers=headers,
        )
        self.assertEqual(status, 201, body)
        return body["company"]

    def test_a1_connectors_endpoint_returns_200_json(self):
        acct = self._register_owner("a1")
        status, _, body = _http(self.base, "GET", "/api/connectors", headers=acct["headers"])
        self.assertEqual(status, 200, body)
        self.assertIsInstance(body, dict)
        self.assertIn("connectors", body)

    def test_a2_models_default_not_configured_and_ceo_unreachable(self):
        saved_app_env = os.environ.get("APP_ENV")
        saved_auth_secret = os.environ.get("ZONATA_AUTH_SECRET")
        os.environ["ZONATA_AUTH_SECRET"] = "test-prompt01-auth-secret-32bytes-minimum"
        os.environ["APP_ENV"] = "staging"
        try:
            acct = self._register_owner("a2")
            self._create_company(acct["headers"], f"ModelCheck Co {uuid.uuid4().hex[:4]}")
            status, _, body = _http(self.base, "GET", "/api/models", headers=acct["headers"])
            self.assertEqual(status, 200, body)
            self.assertEqual(body["default"]["provider"], "NOT_CONFIGURED")
            self.assertEqual(body["default"]["model"], "NOT_CONFIGURED")
            self.assertEqual(body.get("canary"), "NOT_CONFIGURED")
            models = body.get("models") or {}
            self.assertTrue(len(models) > 0)
            for model_id, info in models.items():
                self.assertIn("source_url", info, model_id)
                self.assertIn("checked_on", info, model_id)
                if not info.get("source_url") or not info.get("checked_on"):
                    self.assertEqual(info.get("verification_status"), "UNVERIFIED", model_id)

            st_onb, _, _ = _http(
                self.base,
                "POST",
                "/api/onboard",
                {"name": "ModelCheck Onb", "company_type": "saas", "description": "SaaS"},
                headers=acct["headers"],
            )
            self.assertEqual(st_onb, 409)
            st_chat, _, chat_body = _http(
                self.base,
                "POST",
                "/api/chat",
                {"message": "Give me a concise company status update."},
                headers=acct["headers"],
            )
            self.assertEqual(st_chat, 200, chat_body)
            self.assertIn("No language model is currently reachable", chat_body.get("ceo_response", ""))
        finally:
            if saved_app_env is None:
                os.environ.pop("APP_ENV", None)
            else:
                os.environ["APP_ENV"] = saved_app_env
            if saved_auth_secret is None:
                os.environ.pop("ZONATA_AUTH_SECRET", None)
            else:
                os.environ["ZONATA_AUTH_SECRET"] = saved_auth_secret

    def test_a3_and_a4_standalone_export_zip_and_tenant_isolation(self):
        owner_a = self._register_owner("expa")
        owner_b = self._register_owner("expb")
        comp = self._create_company(owner_a["headers"], f"Export Co {uuid.uuid4().hex[:5]}")
        cid = comp["id"]

        sample_text = "Confidential Company Policy Document v1"
        file_sha = hashlib.sha256(sample_text.encode("utf-8")).hexdigest()
        f_status, _, f_body = _http(
            self.base,
            "POST",
            f"/api/v1/companies/{cid}/files",
            {
                "filename": "policy.txt",
                "mime_type": "text/plain",
                "size_bytes": len(sample_text.encode("utf-8")),
                "sha256": file_sha,
                "text_sample": sample_text,
            },
            headers=owner_a["headers"],
        )
        self.assertEqual(f_status, 201, f_body)

        r_status, _, r_body = _http(
            self.base,
            "POST",
            "/api/records",
            {
                "title": "Fire Safety Certificate",
                "record_type": "compliance",
                "folder_path": "/Compliance/Safety",
                "department": "Operations",
                "content": "Valid through 2027",
                "attributes": {"secret_token": "should-never-export-token", "badge": "FIRE-2027"},
            },
            headers=owner_a["headers"],
        )
        self.assertEqual(r_status, 200, r_body)

        # Path-traversal upload attempt via /api/files must NEVER read arbitrary host/repo files
        ef_status, _, ef_body = _http(
            self.base,
            "POST",
            "/api/files",
            {
                "name": "evil.txt",
                "department": "Operations",
                "storage_path": "../../api_server.py",
                "content": "benign metadata only",
            },
            headers=owner_a["headers"],
        )
        self.assertEqual(ef_status, 200, ef_body)
        self.assertNotIn("..", str((ef_body.get("file") or {}).get("storage_path", "")))
        self.assertTrue(
            str((ef_body.get("file") or {}).get("storage_path", "")).startswith(
                f"storage/files/{owner_a['tenant']['tenant_id']}/"
            ),
            ef_body,
        )

        # Seed a secret setting (api_developer_key_vault) via SettingsService and
        # assert the plaintext secret never leaks into exported tables/*.json.
        from core.settings_service import settings_service

        settings_service.update_single_setting(
            owner_a["tenant"]["tenant_id"],
            cid,
            "api_developer_key_vault",
            "zonata_dev_secret_987654",
            actor="Owner",
            actor_role="OWNER",
        )

        # Seed ephemeral session state; export must not include session tables or their contents.
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO browser_sessions "
                "(session_id, tenant_id, company_id, agent_id, runtime_id, status, tabs_json, auth_state, "
                "created_at, expires_at, last_activity) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"bs_{uuid.uuid4().hex[:8]}",
                    owner_a["tenant"]["tenant_id"],
                    cid,
                    "agent_export_probe",
                    "runtime_export_probe",
                    "ACTIVE",
                    json.dumps({"url": "https://example.test", "note": "SECRET_BROWSER_TAB_LEAK"}),
                    "SECRET_BROWSER_AUTH_STATE_LEAK",
                    time.time(),
                    time.time() + 3600,
                    time.time(),
                ),
            )
            conn.commit()

        # Start standalone export
        ex_status, _, ex_body = _http(
            self.base, "POST", f"/api/v1/companies/{cid}/export", {}, headers=owner_a["headers"]
        )
        self.assertIn(ex_status, (200, 201, 202), ex_body)
        job_id = ex_body.get("job_id") or (ex_body.get("job") or {}).get("job_id")
        self.assertTrue(job_id, ex_body)

        # Cross-tenant refusal (A4)
        for method, path in (
            ("POST", f"/api/v1/companies/{cid}/export"),
            ("GET", f"/api/v1/companies/{cid}/export/{job_id}"),
            ("GET", f"/api/v1/companies/{cid}/export/{job_id}/download"),
        ):
            ct_status, _, ct_body = _http(self.base, method, path, {} if method == "POST" else None, headers=owner_b["headers"])
            self.assertEqual(ct_status, 404, (method, path, ct_body))

        # Job status (A3)
        st_status, _, st_body = _http(
            self.base, "GET", f"/api/v1/companies/{cid}/export/{job_id}", headers=owner_a["headers"]
        )
        self.assertEqual(st_status, 200, st_body)
        self.assertEqual(st_body["job"]["status"], "READY")

        # Download zip (A3)
        dl_status, dl_headers, dl_bytes = _http(
            self.base, "GET", f"/api/v1/companies/{cid}/export/{job_id}/download", headers=owner_a["headers"]
        )
        self.assertEqual(dl_status, 200)
        self.assertIn("application/zip", dl_headers.get("Content-Type", ""))
        self.assertIsInstance(dl_bytes, (bytes, bytearray))
        self.assertTrue(dl_bytes.startswith(b"PK\x03\x04"))

        with zipfile.ZipFile(io.BytesIO(dl_bytes)) as zf:
            names = set(zf.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("SHA256SUMS", names)
            self.assertTrue(any(n.startswith("tables/") and n.endswith(".json") for n in names), names)
            self.assertTrue(any(n.startswith("records/") for n in names), names)

            # Verify SHA256SUMS lines match every referenced member's real digest
            sums_raw = zf.read("SHA256SUMS").decode("utf-8").strip().splitlines()
            self.assertTrue(len(sums_raw) >= 3)
            for line in sums_raw:
                digest, rel_name = line.split("  ", 1)
                self.assertIn(rel_name, names)
                actual = hashlib.sha256(zf.read(rel_name)).hexdigest()
                self.assertEqual(digest, actual, rel_name)

            # Never leak owner password or password_hash/secret fields inside zip
            all_text = ""
            for member in names:
                raw_m = zf.read(member)
                try:
                    all_text += "\n" + raw_m.decode("utf-8")
                except UnicodeDecodeError:
                    pass
            self.assertNotIn(owner_a["password"], all_text)
            self.assertNotIn('"password_hash"', all_text)
            self.assertNotIn("should-never-export-token", all_text)
            self.assertNotIn("zonata_dev_secret_987654", all_text)
            self.assertNotIn("SECRET_BROWSER_TAB_LEAK", all_text)
            self.assertNotIn("SECRET_BROWSER_AUTH_STATE_LEAK", all_text)
            self.assertNotIn("RoboAssistantRequestHandler", all_text)
            self.assertFalse(any(n == "tables/enterprise_secret_vault.json" for n in names))
            self.assertFalse(any(n == "tables/browser_sessions.json" for n in names))

        # Company stays active (not moved to PENDING_DELETION or DELETED)
        c_status, _, c_body = _http(self.base, "GET", f"/api/v1/companies/{cid}", headers=owner_a["headers"])
        self.assertEqual(c_status, 200, c_body)
        comp_obj = c_body.get("company") or c_body
        self.assertNotIn(comp_obj["status"], ("PENDING_EXPORT", "PENDING_DELETION", "DELETED"))

        # Evidence ledger / audit recorded the standalone export
        a_status, _, a_body = _http(self.base, "GET", f"/api/v1/companies/{cid}/audit", headers=owner_a["headers"])
        self.assertEqual(a_status, 200, a_body)
        self.assertTrue(any("export" in str(ev.get("action", "")) for ev in a_body.get("events", [])))

    def test_a5_records_and_owner_in_nav_menu_and_export_button_decoupled(self):
        node = "node"
        script = r"""
        const fs = require('fs');
        const vm = require('vm');
        const domNodes = [];
        global.window = global;
        global.document = {
          documentElement: { setAttribute(){}, getAttribute(){ return 'light'; } },
          body: { appendChild(){} },
          getElementById: () => null,
          querySelector: () => null,
          querySelectorAll: () => [],
          createElement: () => ({ style:{}, classList:{ toggle(){}, add(){}, contains:()=>false }, setAttribute(){}, querySelector:()=>null, querySelectorAll:()=>[], appendChild(){} }),
          addEventListener: () => {}
        };
        global.localStorage = { getItem: () => null, setItem: () => {} };
        global.URACore = {
          t: (k) => k, escapeHtml: (s) => String(s), readSettings: () => ({ hidden: [], terminalOn: true }),
          api: async () => ({}), notificationVisible: () => true, isQuietHours: () => false,
          formatTime: () => '12:00', timeAgo: () => '1m', toArray: (d) => Array.isArray(d) ? d : []
        };
        global.Icon = (o) => `<svg data-icon="${o.name}"></svg>`;
        vm.runInThisContext(fs.readFileSync('web/ura_screens.js', 'utf8'));
        const navIds = window.URAScreens.NAV.map(x => x.id);
        const rec = window.URAScreens.screenById('records');
        const own = window.URAScreens.screenById('owner');
        const rRec = window.URAScreens.resolve('/records');
        const rOwn = window.URAScreens.resolve('/owner');
        const html = fs.readFileSync('web/index.html', 'utf8');
        const overviewJs = fs.readFileSync('web/company_setup_overview.js', 'utf8');
        console.log(JSON.stringify({
          navIds,
          hasRecords: navIds.includes('records'),
          hasOwner: navIds.includes('owner'),
          recRoute: rec && rec.route,
          ownRoute: own && own.route,
          rRec, rOwn,
          hasViewOwner: html.includes('id="view-owner"'),
          hasViewRecords: html.includes('id="view-records"'),
          exportOpensDeleteModal: /if\s*\(\s*action\s*===\s*'export'\s*\)\s*\{\s*if\s*\(\s*window\.CompanySetupDelete/.test(overviewJs)
        }));
        """
        proc = subprocess.run(
            [node, "-e", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        info = json.loads(proc.stdout.strip())
        self.assertTrue(info["hasRecords"], info)
        self.assertTrue(info["hasOwner"], info)
        self.assertEqual(info["recRoute"], "/records", info)
        self.assertEqual(info["ownRoute"], "/owner", info)
        self.assertEqual((info["rRec"] or {}).get("screen"), "records", info)
        self.assertEqual((info["rOwn"] or {}).get("screen"), "owner", info)
        self.assertTrue(info["hasViewRecords"], info)
        self.assertTrue(info["hasViewOwner"], info)
        self.assertFalse(info["exportOpensDeleteModal"], "Export button must not open delete wizard")

    def test_a7_internal_tick_runs_daily_improvement_once_per_day(self):
        day1 = 1_800_000_000.0
        day2 = day1 + 86_400.0
        with mock.patch("core.evolution.daily.time.time", return_value=day1):
            st1, _, b1 = _http(
                self.base,
                "POST",
                "/internal/tick",
                {},
                headers={"X-Internal-Tick-Token": "hotfix-tick-token"},
            )
            self.assertEqual(st1, 200, b1)
            self.assertIn("daily_improvement", b1)
            self.assertNotEqual(b1["daily_improvement"].get("status"), "ALREADY_RUN")
            self.assertEqual(b1["daily_improvement"].get("model_status"), "NOT_CONFIGURED")
            self.assertEqual(b1["daily_improvement"].get("proposed"), 0)

            st2, _, b2 = _http(
                self.base,
                "POST",
                "/internal/tick",
                {},
                headers={"X-Internal-Tick-Token": "hotfix-tick-token"},
            )
            self.assertEqual(st2, 200, b2)
            self.assertEqual(b2["daily_improvement"].get("status"), "ALREADY_RUN")

        with mock.patch("core.evolution.daily.time.time", return_value=day2):
            st3, _, b3 = _http(
                self.base,
                "POST",
                "/internal/tick",
                {},
                headers={"X-Internal-Tick-Token": "hotfix-tick-token"},
            )
            self.assertEqual(st3, 200, b3)
            self.assertNotEqual(b3["daily_improvement"].get("status"), "ALREADY_RUN")

    def test_a9_menu_get_endpoints_smoke_zero_5xx(self):
        failures = []
        # Rotate fresh tenants in batches of 40 requests so tenant rate-limiting does
        # not mask real handler responses.
        chunk_size = 40
        for idx in range(0, len(MENU_GET_ENDPOINTS), chunk_size):
            acct = self._register_owner(f"smoke{idx}")
            self._create_company(acct["headers"], f"Smoke Co {uuid.uuid4().hex[:4]}")
            for endpoint in MENU_GET_ENDPOINTS[idx : idx + chunk_size]:
                status, _, body = _http(self.base, "GET", endpoint, headers=acct["headers"])
                if status >= 500 or status == 429:
                    failures.append((endpoint, status, body))
        self.assertEqual(failures, [], f"Endpoints returned 5xx/429: {failures}")


if __name__ == "__main__":
    unittest.main()
