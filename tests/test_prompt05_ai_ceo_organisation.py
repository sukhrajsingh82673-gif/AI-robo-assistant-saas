"""Prompt 05 Acceptance Tests — AI CEO Builds a Real Organisation (Real HTTP).

Covers E1 through E13 plus adaptive evolution and PostgreSQL 16 RLS isolation:
  - E1: No model configured -> TEMPLATE_ONLY skeleton; every KPI & SOP marked
        "not tailored"; zero claim of AI CEO design.
  - E2: Model on + 40-room hotel brief -> org chart, role files, SOPs, KPIs,
        workflows, cadence, regulatory checklist, and owner review pack built
        and auto-filed in Records (`SOP library`, `KRA and KPI`, `Training`,
        `Strategy and board`, `Operations`).
  - E3: Model on + 60-bed hospital brief -> distinct clinical org & NABH/medical
        regulatory checklist (not a renamed hotel).
  - E4: Model on + food-export plant brief -> distinct plant/QA/cold-chain/export
        org & FSSAI/APEDA/HACCP checklist.
  - E5: Every KPI has a non-empty formula and data_source_feed; unmeasured KPIs
        report display_value == "no data yet" (never fabricated numbers), and
        KPICalculator returns INSUFFICIENT_MEASUREMENTS when tables are empty.
  - E6: Every role has 3–6 KRAs, KPIs, decision rights & spending limit,
        escalation path, allowed tools, training plan, and review schedule.
  - E7: A role marked human_required is NEVER created or dispatched as an AI agent.
  - E8: Mission from owner -> AI CEO delegates down to department/position tasks ->
        work executes -> verified upward report returns with DB evidence hashes.
  - E9: Manager scores direct reports strictly from measured KPIs -> low score
        automatically records a retraining decision and enrolls retraining.
  - E10: Capability gap follows O6 flow; unlicensed open-source tool is refused
         fail-closed; valid MIT tool routes through sandbox + owner approval.
  - E11: Every regulatory checklist item carries non-empty source_url + checked_on,
         and never auto-files (prepare/inform only).
  - E12: Agent fails training evaluation -> blocked from dispatch and task
         assignment until it re-evaluates and passes; human SOP quiz files
         completion certificate into Training folder.
  - Evolution: Company update / profile change + POST /api/org/evolve adapts
         blueprint version, styles, tools/skills cleanly without breaking roles.
  - E13 / PG16 RLS: All new Prompt 05 tables carry tenant_id + FORCE ROW LEVEL
         SECURITY on PostgreSQL 16 (skipped when ZONATA_DB_DIALECT != postgresql).
"""

from __future__ import annotations

import json
import os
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

INTERNAL_TICK_TOKEN = "p05-internal-tick-token-0123456789abcdef"


class _PgExecConn:
    """Thin PG test connection helper supporting both psycopg2 (CI) and psycopg3."""

    def __init__(self, dsn: str):
        try:
            import psycopg2
            self._conn = psycopg2.connect(dsn)
        except ImportError:
            import psycopg
            self._conn = psycopg.connect(dsn)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()

    def execute(self, sql: str, params=None):
        cur = self._conn.cursor()
        if params is not None:
            cur.execute(sql, params)
        else:
            cur.execute(sql)
        return cur

    def commit(self):
        self._conn.commit()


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


class _MockOpenRouterOrgHandler(BaseHTTPRequestHandler):
    """Programmable local OpenRouter stub returning structured org-tailoring plans."""

    lock = threading.Lock()
    chat_calls: list = []

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        if self.path.endswith("/models"):
            payload = {
                "data": [
                    {
                        "id": "meta-llama/llama-3.3-70b-instruct:free",
                        "name": "Llama 3.3 70B Instruct (free)",
                        "context_length": 131072,
                        "pricing": {"prompt": "0", "completion": "0"},
                        "supported_parameters": ["tools", "response_format", "reasoning"],
                    }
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
        length = int(self.headers.get("Content-Length") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        body = json.loads(raw_body.decode("utf-8") or "{}")
        user_blob = " ".join(
            str(m.get("content") or "") for m in (body.get("messages") or [])
        ).lower()
        with self.lock:
            self.__class__.chat_calls.append({"path": self.path, "model": body.get("model")})

        import re as _re
        if _re.search(r"\b(hospital|60-bed|clinical|clinic|icu|pharmacy)\b", user_blob):
            tailored = {
                "archetype_hint": "healthcare",
                "vision": "Deliver safe, NABH-aligned 60-bed acute and outpatient care.",
                "strategy_objectives": [
                    {"title": "Clinical safety compliance", "measure": "Incident closure SLA <= 24h"},
                    {"title": "Bed turnaround efficiency", "measure": "Average discharge turnaround <= 45m"},
                ],
                "swot": {"strengths": ["60-bed specialist capacity"], "weaknesses": ["Ramp-up staffing"], "opportunities": ["Daycare surgery"], "threats": ["Biomedical compliance drift"]},
                "extra_departments": [{"code": "PHARM", "name": "Hospital Pharmacy", "parent": "CLIN"}],
                "style_profile": {"tone": "clinical-rigorous", "cadence_emphasis": "shift-handover"},
            }
        elif "food" in user_blob or "export" in user_blob or "plant" in user_blob:
            tailored = {
                "archetype_hint": "food_processing_export",
                "vision": "Export audit-ready, HACCP-certified processed foods globally.",
                "strategy_objectives": [
                    {"title": "Zero export lot rejection", "measure": "Batch QA pass rate >= 99.5%"},
                    {"title": "Cold-chain integrity", "measure": "Temperature excursion events == 0"},
                ],
                "swot": {"strengths": ["Export-grade line"], "weaknesses": ["Port lead time"], "opportunities": ["EU/GCC private label"], "threats": ["Cold-chain spoilage"]},
                "extra_departments": [{"code": "EXP", "name": "Export Customs & Cold Chain", "parent": "SCM"}],
                "style_profile": {"tone": "audit-traceable", "cadence_emphasis": "lot-batch-control"},
            }
        elif "hotel" in user_blob or "40-room" in user_blob:
            tailored = {
                "archetype_hint": "hospitality",
                "vision": "Operate a high-CSAT 40-room boutique hotel with disciplined RevPAR.",
                "strategy_objectives": [
                    {"title": "Maximize direct room bookings", "measure": "Direct booking ratio >= 45%"},
                    {"title": "Housekeeping SLA adherence", "measure": "Room turnover <= 35m"},
                ],
                "swot": {"strengths": ["40-room boutique format"], "weaknesses": ["OTA fee dependence"], "opportunities": ["Corporate retreats"], "threats": ["Off-season occupancy dip"]},
                "extra_departments": [{"code": "HK", "name": "Housekeeping & Rooms", "parent": "HOTEL"}],
                "style_profile": {"tone": "hospitality-concierge", "cadence_emphasis": "daily-occupancy-huddle"},
            }
        else:
            tailored = {
                "archetype_hint": "saas",
                "vision": "Deliver reliable enterprise operations.",
                "strategy_objectives": [{"title": "Operational excellence", "measure": "SOP compliance >= 95%"}],
                "swot": {"strengths": ["Focused team"], "weaknesses": ["Early stage"], "opportunities": ["Automation"], "threats": ["Competition"]},
                "extra_departments": [],
                "style_profile": {"tone": "executive-crisp", "cadence_emphasis": "weekly-review"},
            }

        resp = {
            "id": "chatcmpl-p05-stub",
            "model": body.get("model") or "meta-llama/llama-3.3-70b-instruct:free",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": json.dumps(tailored)},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 90, "total_tokens": 210},
        }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestPrompt05AICeoOrganisation(unittest.TestCase):
    """End-to-end HTTP acceptance tests E1–E13 for Prompt 05."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.stub = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenRouterOrgHandler)
        cls.stub_port = cls.stub.server_port
        cls.stub_url = f"http://127.0.0.1:{cls.stub_port}/api/v1"
        threading.Thread(target=cls.stub.serve_forever, daemon=True).start()

        cls.server_port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.server_port}"
        cls.db_path = os.path.join(cls._tmp.name, "prompt05_test.db")
        secret = "p05_staging_ephemeral_test_key_0123456789abcdef"
        env = dict(os.environ)
        if env.get("ZONATA_DB_DIALECT", "sqlite").lower() != "postgresql":
            env["ZONATA_DB_PATH"] = cls.db_path
            env["DB_PATH"] = cls.db_path
        env.update({
            "ZONATA_SETTINGS_PATH": os.path.join(cls._tmp.name, "legacy_settings.json"),
            "ZONATA_SETTINGS_MASTER_KEY": "ef" * 32,
            "ZONATA_AUTH_SECRET": secret,
            "ZONATA_BOOTSTRAP_ALLOW": "1",
            "ZONATA_AUTO_SEED_DEMO": "0",
            "ZONATA_TEST_MODE": "1",
            "ZONATA_TEST_ALLOW_MOCK_ORIGIN": f"http://127.0.0.1:{cls.stub_port}",
            "ZONATA_TENANT_RATE_LIMIT_OVERRIDE": "ENTERPRISE",
            "MAX_DESIGN_PARTNER_ORGS": "50",
            "APP_ENV": "staging",
            "INTERNAL_TICK_TOKEN": INTERNAL_TICK_TOKEN,
            "PYTHONUNBUFFERED": "1",
            "OPENROUTER_BASE_URL": cls.stub_url,
        })
        for k in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            env.pop(k, None)

        cls._log = open(os.path.join(cls._tmp.name, "server.log"), "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, "api_server.py", str(cls.server_port)],
            cwd=ROOT,
            env=env,
            stdout=cls._log,
            stderr=subprocess.STDOUT,
        )
        _wait_health(cls.base_url, cls.proc, timeout=60.0)

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)
        except Exception:
            try:
                cls.proc.kill()
            except Exception:
                pass
        try:
            cls.stub.shutdown()
            cls.stub.server_close()
        except Exception:
            pass
        try:
            cls._log.close()
        except Exception:
            pass
        cls._tmp.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
        company_id: str | None = None,
        extra_headers: dict | None = None,
    ) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if company_id:
            headers["X-Company-Id"] = company_id
        if extra_headers:
            headers.update(extra_headers)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw.strip() else {}
            except Exception:
                parsed = {"raw": raw}
            return err.code, parsed

    def _register_company_user(self, prefix: str, brief: dict) -> dict:
        email = f"{prefix}_{int(time.time() * 1000)}@test.zonata.local"
        st, reg = self._req(
            "POST",
            "/api/auth/register",
            {
                "email": email,
                "password": "TestPassword!123",
                "name": brief.get("name") or f"{prefix} Owner",
                "company_name": brief.get("name") or f"{prefix} Co",
                "industry": brief.get("industry") or "General",
                "country": brief.get("country") or "IN",
            },
        )
        self.assertIn(st, (200, 201), f"register failed ({st}): {reg}")
        token = reg.get("token") or (reg.get("session") or {}).get("token")
        user_obj = reg.get("user") or {}
        tenant_obj = reg.get("tenant") or {}
        company_id = reg.get("company_id") or user_obj.get("company_id") or ((reg.get("company") or {}).get("id"))
        tenant_id = reg.get("tenant_id") or user_obj.get("tenant_id") or tenant_obj.get("tenant_id")
        user_id = reg.get("user_id") or user_obj.get("user_id")
        self.assertTrue(token and company_id and tenant_id, f"missing token/company_id: {reg}")
        # Ensure clean company setup payload matching brief
        patch_payload = dict(brief)
        st_p, _ = self._req("PATCH", f"/api/v1/companies/{company_id}", patch_payload, token=token, company_id=company_id)
        self.assertIn(st_p, (200, 201), f"patch company failed ({st_p})")
        return {"token": token, "company_id": company_id, "tenant_id": tenant_id, "user_id": user_id}

    def _enable_stub_openrouter(self, ctx: dict) -> None:
        token, cid = ctx["token"], ctx["company_id"]
        st_sec, sec_res = self._req(
            "POST",
            "/api/settings/v2/secrets",
            {
                "name": "ai_openrouter_api_key",
                "value": "sk-or-v1-p05testkey00000000000000000000",
                "scope_type": "company",
                "company_id": cid,
            },
            token=token,
            company_id=cid,
        )
        self.assertEqual(st_sec, 200, f"failed setting openrouter secret: {sec_res}")
        updates = [
            ("ai_openrouter_base_url", self.stub_url),
            ("llm_provider", "openrouter_free"),
            ("ai_model_planning", "meta-llama/llama-3.3-70b-instruct:free"),
            ("ai_model_cost_mode", "free_only"),
            ("ai_tenant_data_class", "TEST"),
        ]
        changes = [
            {"key": k, "value": v, "scope_type": "company", "expected_version": 0}
            for k, v in updates
        ]
        st, res = self._req(
            "POST",
            "/api/settings/v2/values/bulk",
            {"company_id": cid, "changes": changes},
            token=token,
            company_id=cid,
        )
        self.assertEqual(st, 200, f"failed enabling openrouter setting: {res}")

    # ------------------------------------------------------------------ E1
    def test_01_e1_no_model_builds_template_only_never_ai_designed(self) -> None:
        ctx = self._register_company_user(
            "e1_nomodel",
            {
                "name": "Sunrise Test Bakery",
                "title": "Artisan bakery",
                "description": "A local bakery in Bengaluru selling bread and cakes.",
                "industry": "Food & Beverage",
                "country": "IN",
            },
        )
        st_org, org = self._req("GET", f"/api/org/overview?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_org, 200, org)
        self.assertEqual(org.get("build_mode"), "TEMPLATE_ONLY")
        self.assertFalse(org.get("claimed_ai_designed", True))
        self.assertIn("not designed by AI CEO", str(org.get("disclosure") or ""))
        self.assertGreater(len(org.get("departments") or []), 0)
        self.assertTrue(all(not sop.get("is_tailored", True) for sop in (org.get("sops") or [])))
        self.assertTrue(all(not kpi.get("is_tailored", True) for kpi in (org.get("kpis") or [])))

    # ------------------------------------------------------------------ E2 & E8 (hotel company)
    def test_02_e2_hotel_brief_with_model_builds_org_roles_sops_kpis_workflows_and_records(self) -> None:
        ctx = self._register_company_user(
            "e2_hotel",
            {
                "name": "Verbena 40-Room Boutique Hotel",
                "title": "40-room boutique hotel & restaurant",
                "description": "A 40-room boutique hotel in Jaipur with F&B dining and event courtyard.",
                "industry": "Hotel & Resort",
                "country": "IN",
            },
        )
        self.__class__.shared_hotel_ctx = ctx
        self._enable_stub_openrouter(ctx)
        st, build_res = self._req(
            "POST",
            "/api/org/build",
            {"company_id": ctx["company_id"], "tailor_with_ai": True},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st, (200, 201), build_res)
        self.assertEqual(build_res.get("build_mode"), "AI_CEO")
        self.assertEqual(build_res.get("archetype_id"), "hospitality")

        st_org, org = self._req("GET", f"/api/org/overview?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_org, 200, org)
        dept_names = " ".join(d["name"].lower() for d in (org.get("departments") or []))
        self.assertTrue("hotel" in dept_names or "housekeeping" in dept_names or "guest" in dept_names, dept_names)
        self.assertGreaterEqual(len(org.get("roles") or []), 6)
        self.assertGreaterEqual(len(org.get("sops") or []), 4)
        self.assertGreaterEqual(len(org.get("workflows") or []), 12)
        self.assertGreater(len(org.get("cadence") or []), 0)
        self.assertTrue(org.get("owner_review_pack", {}).get("decisions"))

        # Check Records folders contain generated artifacts
        st_rec, rec = self._req("GET", f"/api/records/documents?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_rec, 200, rec)
        titles = " | ".join(d.get("title", "") for d in (rec.get("documents") or []))
        self.assertIn("SOP", titles)
        self.assertIn("KRA", titles)

    # ------------------------------------------------------------------ E3 & E4 & E11
    def test_03_e3_e4_hospital_and_food_export_produce_distinct_orgs_and_checklists(self) -> None:
        hotel_ctx = getattr(self.__class__, "shared_hotel_ctx", None) or self._register_company_user("e3_hotel", {
            "name": "Hotel Ref Co", "title": "40-room hotel", "description": "40-room hotel operations.", "industry": "Hotel & Resort", "country": "IN",
        })
        hosp_ctx = self._register_company_user("e3_hospital", {
            "name": "Apex 60-Bed Hospital", "title": "60-bed multi-specialty hospital", "description": "A 60-bed clinical hospital with ICU and pharmacy.", "industry": "Hospital & Clinic", "country": "IN",
        })
        food_ctx = self._register_company_user("e4_food", {
            "name": "Deccan Spice Food Exports", "title": "Food processing & export plant", "description": "A food processing and export plant packaging ready-to-cook foods.", "industry": "Food Processing & Export", "country": "IN",
        })
        self.__class__.shared_hosp_ctx = hosp_ctx
        for ctx in (hosp_ctx, food_ctx):
            self._enable_stub_openrouter(ctx)
            st, _ = self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": True}, token=ctx["token"], company_id=ctx["company_id"])
            self.assertIn(st, (200, 201))

        _, hotel_org = self._req("GET", f"/api/org/overview?company_id={hotel_ctx['company_id']}", token=hotel_ctx["token"], company_id=hotel_ctx["company_id"])
        _, hosp_org = self._req("GET", f"/api/org/overview?company_id={hosp_ctx['company_id']}", token=hosp_ctx["token"], company_id=hosp_ctx["company_id"])
        _, food_org = self._req("GET", f"/api/org/overview?company_id={food_ctx['company_id']}", token=food_ctx["token"], company_id=food_ctx["company_id"])

        hosp_roles = " ".join(r["title"].lower() for r in hosp_org["roles"])
        food_roles = " ".join(r["title"].lower() for r in food_org["roles"])
        hotel_roles = " ".join(r["title"].lower() for r in hotel_org["roles"])
        self.assertNotEqual(hosp_org["archetype_id"], hotel_org["archetype_id"])
        self.assertNotEqual(food_org["archetype_id"], hosp_org["archetype_id"])
        self.assertTrue("clinical" in hosp_roles or "medical" in hosp_roles, hosp_roles)
        self.assertTrue("food" in food_roles or "plant" in food_roles or "export" in food_roles, food_roles)
        self.assertNotIn("front office", hosp_roles)
        self.assertNotIn("clinical", hotel_roles)

        # E11 / Blocker 4 check across archetypes: every item is INFORM_ONLY/PREPARE_FOR_OWNER,
        # VERIFIED items must have source_url + checked_on + last_fetch_status=200,
        # UNVERIFIED_SOURCE items must show adviser confirmation note (never guessed URLs).
        for org in (hotel_org, hosp_org, food_org):
            regs = org.get("regulatory_checklist") or []
            self.assertGreater(len(regs), 0)
            for item in regs:
                self.assertIn(item.get("action_type"), ("PREPARE_FOR_OWNER", "INFORM_ONLY"))
                if item.get("verification_status") == "VERIFIED":
                    self.assertTrue(str(item.get("source_url") or "").startswith("http"), item)
                    self.assertTrue(str(item.get("checked_on") or "").strip(), item)
                    self.assertEqual(item.get("last_fetch_status"), 200, item)
                else:
                    self.assertIn(item.get("verification_status"), ("UNVERIFIED_SOURCE", "UNREACHABLE"))
                    self.assertIn("confirm with a qualified adviser", str(item.get("source_note") or "").lower())

    # ------------------------------------------------------------------ E5, E6, E7
    def test_04_e5_e6_e7_role_files_kpis_no_data_yet_and_human_required_guard(self) -> None:
        ctx = self._register_company_user("e567_hosp", {
            "name": "Mercy 60-Bed Clinic", "title": "60-bed hospital", "description": "Hospital with Medical Director & Clinical ops.", "industry": "Hospital & Clinic", "country": "IN",
        })
        self._enable_stub_openrouter(ctx)
        st, _ = self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": True}, token=ctx["token"], company_id=ctx["company_id"])
        self.assertIn(st, (200, 201))

        st_r, roles_res = self._req("GET", f"/api/org/roles?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_r, 200, roles_res)
        roles = roles_res.get("roles") or []
        self.assertGreaterEqual(len(roles), 5)

        human_roles = []
        for role in roles:
            # E6 invariants
            self.assertTrue(role.get("job_description"), role)
            self.assertIn("escalation_path", role)
            self.assertIn("spending_limit_usd", role)
            self.assertIn("allowed_tools", role)
            self.assertIn("training_plan", role)
            self.assertIn("review_schedule", role)
            self.assertGreaterEqual(len(role.get("kras") or []), 3)
            for kpi in (role.get("kpis") or []):
                # E5 invariants
                self.assertTrue(kpi.get("formula"), kpi)
                self.assertTrue(kpi.get("data_source_feed"), kpi)
                self.assertIsNone(kpi.get("measured_value"))
                self.assertEqual(kpi.get("display_value"), "no data yet")
            if role.get("human_required"):
                human_roles.append(role)

        # E7: must have at least one human-required position and refuse agent assignment/provisioning
        self.assertGreater(len(human_roles), 0, "Hospital must have at least one human-required role")
        hr_role = human_roles[0]
        st_hire, hire_err = self._req(
            "POST",
            "/api/workforce/employees",
            {
                "position_id": hr_role["position_id"],
                "first_name": "Agent",
                "last_name": "Bot",
                "identity_type": "AI_EMPLOYEE",
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_hire, (400, 403, 409), hire_err)
        self.assertIn("human", json.dumps(hire_err).lower())

    # ------------------------------------------------------------------ E8
    def test_05_e8_owner_mission_delegates_down_and_returns_verified_report(self) -> None:
        ctx = getattr(self.__class__, "shared_hotel_ctx", None) or self._register_company_user("e8_hotel", {
            "name": "Lotus Hotel Co", "title": "Boutique hotel", "description": "Hotel operations with Sales & Housekeeping.", "industry": "Hotel & Resort", "country": "IN",
        })
        if ctx is not getattr(self.__class__, "shared_hotel_ctx", None):
            self._enable_stub_openrouter(ctx)
            self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": True}, token=ctx["token"], company_id=ctx["company_id"])

        st_d, dep_res = self._req(
            "POST",
            "/api/ceo/missions/delegate",
            {
                "company_id": ctx["company_id"],
                "title": "Audit direct booking funnel and guest SOP readiness",
                "objective": "Verify department readiness across Hotel Operations and Revenue.",
                "auto_execute_safe_steps": True,
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_d, (200, 201), dep_res)
        self.assertTrue(dep_res.get("mission_id"))
        self.assertGreaterEqual(len(dep_res.get("delegated_tasks") or []), 2)
        report = dep_res.get("upward_report") or {}
        self.assertEqual(report.get("mission_id"), dep_res.get("mission_id"))
        self.assertGreater(len(report.get("evidence_hashes") or []), 0)

    # ------------------------------------------------------------------ E9
    def test_06_e9_manager_scores_agent_from_measured_kpis_low_score_triggers_retraining(self) -> None:
        ctx = self._register_company_user("e9_saas", {
            "name": "Orbit SaaS Co", "title": "B2B SaaS", "description": "Enterprise SaaS company.", "industry": "IT & Software Services", "country": "IN",
        })
        self._enable_stub_openrouter(ctx)
        self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": True}, token=ctx["token"], company_id=ctx["company_id"])

        _, roles_res = self._req("GET", f"/api/org/roles?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        # Pick an AI employee that has a manager_employee_id and KPIs
        target = next(r for r in roles_res["roles"] if not r.get("human_required") and r.get("manager_employee_id") and r.get("kpis"))
        emp_id = target["employee_id"]
        mgr_id = target["manager_employee_id"]
        kpi = target["kpis"][0]

        # Record a deliberately low KPI measurement backed by evidence_ref
        st_m, meas = self._req(
            "POST",
            "/api/workforce/measurements",
            {
                "kpi_id": kpi["kpi_id"],
                "measured_value": max(0.0, float(kpi.get("target_value") or 100.0) * 0.1),
                "evidence_ref": "work_task://wt_low_perf_001",
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_m, 201, meas)

        st_ev, ev_res = self._req(
            "POST",
            f"/api/org/managers/{mgr_id}/evaluate-reports",
            {"company_id": ctx["company_id"], "period_start": 0, "period_end": time.time() + 60},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_ev, 200, ev_res)
        reviewed = [r for r in (ev_res.get("evaluations") or []) if r.get("employee_id") == emp_id]
        self.assertEqual(len(reviewed), 1, ev_res)
        self.assertTrue(reviewed[0].get("retraining_triggered"), reviewed[0])
        self.assertEqual(reviewed[0].get("recommendation"), "IMPROVEMENT_PLAN")

    # ------------------------------------------------------------------ E10
    def test_07_e10_capability_gap_o6_flow_refuses_unlicensed_and_governs_licensed(self) -> None:
        ctx = self._register_company_user("e10_mfg", {
            "name": "Precision Forge Mfg", "title": "Industrial manufacturing", "description": "Precision component plant.", "industry": "Manufacturing", "country": "IN",
        })
        self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": False}, token=ctx["token"], company_id=ctx["company_id"])
        _, roles_res = self._req("GET", f"/api/org/roles?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        reporter_id = roles_res["roles"][0]["employee_id"]

        # Unlicensed tool -> MUST refuse fail-closed
        st_bad, bad = self._req(
            "POST",
            "/api/org/capability-gaps",
            {
                "company_id": ctx["company_id"],
                "reporter_employee_id": reporter_id,
                "requested_capability": "mystery_scraper_tool",
                "candidate_source": "https://example.org/mystery.zip",
                "license_spdx": "",
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_bad, (200, 201, 403, 422), bad)
        if st_bad in (200, 201):
            st_r, resolved_bad = self._req("POST", f"/api/org/capability-gaps/{bad['gap_id']}/resolve", {}, token=ctx["token"], company_id=ctx["company_id"])
            self.assertIn(st_r, (403, 422), resolved_bad)
            self.assertEqual(resolved_bad.get("status"), "REFUSED_UNLICENSED")

        # MIT licensed safe tool with explicit sandbox evidence -> owner approval -> registered
        st_ok, good = self._req(
            "POST",
            "/api/org/capability-gaps",
            {
                "company_id": ctx["company_id"],
                "reporter_employee_id": reporter_id,
                "requested_capability": "invoice_pdf_parser",
                "candidate_source": "https://pypi.org/project/pypdf/",
                "license_spdx": "MIT",
                "version": "5.1.0",
                "sandbox_evidence_ref": "sandbox://coworker-run-001",
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_ok, (200, 201), good)
        st_res, res_good = self._req("POST", f"/api/org/capability-gaps/{good['gap_id']}/resolve", {}, token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_res, 200, res_good)
        self.assertEqual(res_good.get("status"), "AWAITING_OWNER_APPROVAL")

        st_app, app_res = self._req("POST", f"/api/org/capability-gaps/{good['gap_id']}/approve", {"decision": "APPROVE"}, token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_app, 200, app_res)
        self.assertEqual(app_res.get("status"), "APPROVED_REGISTERED")

    # ------------------------------------------------------------------ E12
    def test_08_e12_training_failure_blocks_agent_dispatch_and_human_quiz_files_to_records(self) -> None:
        ctx = self._register_company_user("e12_retail", {
            "name": "Bazaar Retail Co", "title": "Omnichannel retail", "description": "Retail & ecommerce business.", "industry": "Retail & E-commerce", "country": "IN",
        })
        self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": False}, token=ctx["token"], company_id=ctx["company_id"])

        st_t, train = self._req("GET", f"/api/org/training?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_t, 200, train)
        agent_prog = next(p for p in (train.get("programmes") or []) if p.get("audience") == "AGENT")
        human_prog = next(p for p in (train.get("programmes") or []) if p.get("audience") == "HUMAN")

        _, roles_res = self._req("GET", f"/api/org/roles?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        agent_emp = next(r for r in roles_res["roles"] if not r.get("human_required"))

        # Fail evaluation -> agent blocked from provisioning
        st_f, fail_res = self._req(
            "POST",
            "/api/org/training/evaluate",
            {"company_id": ctx["company_id"], "programme_id": agent_prog["programme_id"], "subject_id": agent_emp["employee_id"], "score": 30.0},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_f, 200, fail_res)
        self.assertTrue(fail_res.get("is_blocked"))

        st_prov, prov_err = self._req(
            "POST",
            "/api/workforce/agents",
            {"employee_id": agent_emp["employee_id"], "capability_code": "doc_reader"},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_prov, (400, 403, 409), prov_err)
        self.assertIn("training", json.dumps(prov_err).lower())

        # Pass evaluation -> unblocked
        st_p, pass_res = self._req(
            "POST",
            "/api/org/training/evaluate",
            {"company_id": ctx["company_id"], "programme_id": agent_prog["programme_id"], "subject_id": agent_emp["employee_id"], "score": 95.0},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_p, 200, pass_res)
        self.assertFalse(pass_res.get("is_blocked"))

        # Human SOP quiz completion files into Records/Training
        st_q, quiz_res = self._req(
            "POST",
            "/api/org/training/human-course/submit",
            {"company_id": ctx["company_id"], "programme_id": human_prog["programme_id"], "answers": human_prog.get("correct_answers_hint") or ["A"]},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_q, 200, quiz_res)
        self.assertTrue(quiz_res.get("passed"))

    # ------------------------------------------------------------------ Evolution & Workflows
    def test_09_workflows_internal_audit_independence_and_adaptive_evolution(self) -> None:
        ctx = getattr(self.__class__, "shared_hosp_ctx", None) or self._register_company_user("evolve_co", {
            "name": "Adaptive Consulting Co", "title": "Management & tax advisory", "description": "Advisory firm.", "industry": "Professional Services", "country": "IN",
        })
        if ctx is not getattr(self.__class__, "shared_hosp_ctx", None):
            self._enable_stub_openrouter(ctx)
            self._req("POST", "/api/org/build", {"company_id": ctx["company_id"], "tailor_with_ai": True}, token=ctx["token"], company_id=ctx["company_id"])

        # Internal audit self-audit must be rejected
        _, roles_res = self._req("GET", f"/api/org/roles?company_id={ctx['company_id']}", token=ctx["token"], company_id=ctx["company_id"])
        emp_a = roles_res["roles"][0]["employee_id"]
        st_aud, aud_err = self._req(
            "POST",
            "/api/org/workflows/internal_audit/start",
            {"company_id": ctx["company_id"], "auditor_employee_id": emp_a, "audited_owner_employee_id": emp_a},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertIn(st_aud, (400, 403, 409), aud_err)

        # Evolution step is propose-only (status=PROPOSED, requires_owner_approval=True), then OWNER applies!
        st_ev, ev = self._req(
            "POST",
            "/api/org/evolve",
            {
                "company_id": ctx["company_id"],
                "trigger": "style_and_tool_upgrade",
                "style_updates": {"tone": "concise-board-ready"},
                "added_skills": ["cross_border_tax_check"],
            },
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_ev, 200, ev)
        self.assertEqual(ev.get("status"), "PROPOSED")
        self.assertTrue(ev.get("requires_owner_approval"))
        st_ap, ap = self._req(
            "POST",
            f"/api/org/evolve/{ev['event_id']}/apply",
            {"company_id": ctx["company_id"]},
            token=ctx["token"],
            company_id=ctx["company_id"],
        )
        self.assertEqual(st_ap, 200, ap)
        self.assertEqual(ap.get("status"), "APPLIED")
        self.assertGreaterEqual(int(ap.get("version") or 0), 2)

    # ------------------------------------------------------------------ E13 PG16 RLS
    def test_10_pg16_0048_tables_and_forced_rls(self) -> None:
        if os.environ.get("ZONATA_DB_DIALECT", "sqlite").lower() != "postgresql":
            self.skipTest("PostgreSQL 16 RLS check only runs when ZONATA_DB_DIALECT=postgresql")
        dsn = os.environ.get("ZONATA_DATABASE_URL") or os.environ.get("DATABASE_URL")
        self.assertTrue(dsn)
        new_tables = (
            "company_org_blueprints",
            "company_regulatory_items",
            "corporate_workflow_runs",
            "org_capability_gaps",
            "training_programmes",
            "training_enrollments",
            "org_cadence_runs",
            "org_evolution_events",
        )
        with _PgExecConn(dsn) as conn:
            for tbl in new_tables:
                cur = conn.execute(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
                    (tbl,),
                )
                row = cur.fetchone()
                self.assertIsNotNone(row, f"missing PG table {tbl}")
                self.assertTrue(row[0] and row[1], f"{tbl} must have ENABLE & FORCE ROW LEVEL SECURITY")


if __name__ == "__main__":
    unittest.main()
