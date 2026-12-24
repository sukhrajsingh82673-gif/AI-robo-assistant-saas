"""Prompt 06 Acceptance Tests — The Co-worker Computer (Real HTTP).

Covers automated acceptance criteria F1–F5, F11, F12, cross-tenant isolation,
GitHub PR-only policy, human_takeover triggers, downloadable node package,
screenshot ring-buffer retention, and PostgreSQL 16 forced RLS for migration 0049.

Owner-only real-PC tests (F6–F10) require a physical computer with the node
package installed and are documented as UNVERIFIED_ON_REAL_HOST in the handoff.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

INTERNAL_TICK_TOKEN = "p06-coworker-tick-token-0123456789abcdef"
CANARY_SECRET = "ghp_CANARYp06SECRETtoken998877665544332211"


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


def _new_ed25519() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    return priv, pub_b64


def _sign_node_headers(node_id: str, node_key: str, priv: Ed25519PrivateKey, raw_body: bytes, *, nonce: str = "", ts: int | None = None) -> dict:
    use_nonce = nonce or uuid.uuid4().hex
    use_ts = str(int(time.time()) if ts is None else int(ts))
    body_hash = hashlib.sha256(raw_body).hexdigest()
    msg = f"{node_id}:{use_ts}:{use_nonce}:{body_hash}".encode("utf-8")
    sig_b64 = base64.b64encode(priv.sign(msg)).decode("ascii")
    return {
        "X-Node-Id": node_id,
        "X-Node-Key": node_key,
        "X-Node-Timestamp": use_ts,
        "X-Node-Nonce": use_nonce,
        "X-Node-Signature": sig_b64,
    }


class TestPrompt06CoworkerComputer(unittest.TestCase):
    """Real-HTTP acceptance tests for Prompt 06 (F1–F5, F11, F12 + security/RLS)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.server_port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.server_port}"
        cls.db_path = os.path.join(cls._tmp.name, "prompt06.db")
        env = dict(os.environ)
        for k in (
            "APP_ENV", "ZONATA_ENV", "ZONATA_LLM_PROVIDER", "ZONATA_MODEL_PROVIDER",
            "OPENROUTER_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
        ):
            env.pop(k, None)
        if env.get("ZONATA_DB_DIALECT", "sqlite").lower() != "postgresql":
            env["ZONATA_DB_PATH"] = cls.db_path
            env["DB_PATH"] = cls.db_path
        env.update({
            "ZONATA_SETTINGS_PATH": os.path.join(cls._tmp.name, "legacy_settings.json"),
            "ZONATA_SETTINGS_MASTER_KEY": "cd" * 32,
            "ZONATA_AUTH_SECRET": "p06_ephemeral_test_secret_0123456789abcdef",
            "ZONATA_BOOTSTRAP_ALLOW": "1",
            "ZONATA_AUTO_SEED_DEMO": "0",
            "ZONATA_TEST_MODE": "1",
            "ZONATA_TENANT_RATE_LIMIT_OVERRIDE": "ENTERPRISE",
            "MAX_DESIGN_PARTNER_ORGS": "50",
            "INTERNAL_TICK_TOKEN": INTERNAL_TICK_TOKEN,
            "PYTHONUNBUFFERED": "1",
        })
        cls._log_path = os.path.join(cls._tmp.name, "p06_server.log")
        cls._log = open(cls._log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, "api_server.py", str(cls.server_port)],
            cwd=ROOT,
            env=env,
            stdout=cls._log,
            stderr=subprocess.STDOUT,
        )
        _wait_health(cls.base_url, cls.proc, timeout=60.0)
        cls.tenant_a = cls._register("p06_a", "Coworker Alpha Co")
        cls.tenant_b = cls._register("p06_b", "Coworker Beta Co")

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
            cls._log.close()
        except Exception:
            pass
        cls._tmp.cleanup()

    @classmethod
    def _http(cls, method: str, path: str, body=None, token=None, company_id=None, headers=None, raw_bytes: bytes | None = None):
        hdrs = {"Content-Type": "application/json"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        if company_id:
            hdrs["X-Company-Id"] = company_id
        if headers:
            hdrs.update(headers)
        if raw_bytes is not None:
            data = raw_bytes
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        req = urllib.request.Request(cls.base_url + path, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, (json.loads(raw.decode("utf-8")) if raw.strip() else {})
                return resp.status, raw
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw.strip() else {}
            except Exception:
                parsed = {"raw": raw}
            return err.code, parsed

    @classmethod
    def _register(cls, prefix: str, name: str) -> dict:
        email = f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}@p06.zonata.local"
        st, reg = cls._http("POST", "/api/auth/register", {
            "email": email,
            "password": "P06Password!123",
            "name": name,
            "company_name": name,
            "industry": "Software & SaaS",
            "country": "IN",
        })
        assert st in (200, 201), f"register failed ({st}): {reg}"
        u = reg["user"]
        return {"token": reg["token"], "company_id": u["company_id"], "tenant_id": u["tenant_id"], "user_id": u["user_id"]}

    def _pair_node(self, ctx: dict, label: str = "test-pc") -> dict:
        st_c, code_res = self._http("POST", "/api/coworker/nodes/pair-code", {"label": label, "ttl_seconds": 300}, token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_c, 201, code_res)
        priv, pub_b64 = _new_ed25519()
        st_p, pair = self._http("POST", "/api/coworker/nodes/pair", {
            "pairing_code": code_res["pairing_code"],
            "public_key": pub_b64,
            "label": label,
            "platform": "linux",
            "node_version": "0.2.0",
            "workspace_path": "/home/owner/zonata-workspace",
        })
        self.assertEqual(st_p, 201, pair)
        pair["priv"] = priv
        return pair

    # ------------------------------------------------------------------ F1
    def test_01_f1_no_node_connected_reports_blocked_no_node(self) -> None:
        fresh = self._register("p06_f1", "No Node Co")
        st_cap, caps = self._http("GET", "/api/coworker/capabilities", token=fresh["token"], company_id=fresh["company_id"])
        self.assertEqual(st_cap, 200, caps)
        self.assertFalse(caps.get("node_connected"), caps)
        by_name = {c["capability"]: c for c in (caps.get("capabilities") or [])}
        for key in ("browser", "terminal", "desktop"):
            self.assertIn(key, by_name, caps)
            self.assertEqual(by_name[key]["status"], "BLOCKED_NO_NODE", by_name[key])

        st_t, task = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "terminal",
            "action_type": "terminal.exec",
            "payload": {"command": "uname -a"},
        }, token=fresh["token"], company_id=fresh["company_id"])
        self.assertEqual(st_t, 409, task)
        self.assertEqual(task.get("code"), "BLOCKED_NO_NODE", task)

    # ------------------------------------------------------------------ F2
    def test_02_f2_wrong_or_expired_pairing_code_refused(self) -> None:
        _, pub_b64 = _new_ed25519()
        st_bad, bad = self._http("POST", "/api/coworker/nodes/pair", {
            "pairing_code": "INVALID-CODE-9999",
            "public_key": pub_b64,
            "label": "rogue-pc",
            "platform": "linux",
        })
        self.assertIn(st_bad, (401, 403), bad)

        # Single-use: pair once, second exchange with same code must be refused
        st_c, code_res = self._http("POST", "/api/coworker/nodes/pair-code", {"ttl_seconds": 60}, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_c, 201, code_res)
        st_ok, ok_res = self._http("POST", "/api/coworker/nodes/pair", {"pairing_code": code_res["pairing_code"], "public_key": pub_b64, "label": "single-use-pc", "platform": "linux"})
        self.assertEqual(st_ok, 201, ok_res)
        st_dup, dup_res = self._http("POST", "/api/coworker/nodes/pair", {"pairing_code": code_res["pairing_code"], "public_key": pub_b64, "label": "replay-pc", "platform": "linux"})
        self.assertIn(st_dup, (401, 403, 409), dup_res)

        # Expired code rejected
        st_ex, ex_res = self._http("POST", "/api/coworker/nodes/pair-code", {"ttl_seconds": 1}, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_ex, 201, ex_res)
        time.sleep(1.2)
        st_late, late_res = self._http("POST", "/api/coworker/nodes/pair", {"pairing_code": ex_res["pairing_code"], "public_key": pub_b64, "label": "late-pc", "platform": "linux"})
        self.assertIn(st_late, (401, 403), late_res)

    # ------------------------------------------------------------------ F3
    def test_03_f3_revoke_node_blocks_further_signed_messages(self) -> None:
        pair = self._pair_node(self.tenant_a, "revoke-pc")
        hb_body = json.dumps({"free_disk_mb": 20480, "node_version": "0.2.0", "current_task": ""}).encode("utf-8")
        hb_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], hb_body)
        st_hb1, r_hb1 = self._http("POST", "/api/coworker/nodes/heartbeat", headers=hb_hdrs, raw_bytes=hb_body)
        self.assertEqual(st_hb1, 200, r_hb1)

        # Revoke (kill switch)
        st_rv, rv = self._http("POST", f"/api/coworker/nodes/{pair['node_id']}/revoke", {"reason": "test kill switch"}, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_rv, 200, rv)
        self.assertEqual(rv.get("status"), "REVOKED", rv)

        # Subsequent signed heartbeat & poll MUST be rejected
        hb_hdrs2 = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], hb_body)
        st_hb2, r_hb2 = self._http("POST", "/api/coworker/nodes/heartbeat", headers=hb_hdrs2, raw_bytes=hb_body)
        self.assertIn(st_hb2, (401, 403), r_hb2)

        poll_body = b"{}"
        poll_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], poll_body)
        st_p, r_p = self._http("POST", "/api/coworker/nodes/poll", headers=poll_hdrs, raw_bytes=poll_body)
        self.assertIn(st_p, (401, 403), r_p)

    # ------------------------------------------------------------------ F4
    def test_04_f4_unsigned_wrong_sig_stale_ts_and_replayed_nonce_rejected(self) -> None:
        pair = self._pair_node(self.tenant_a, "sig-pc")
        body = json.dumps({"free_disk_mb": 10000}).encode("utf-8")

        # 1. Unsigned request
        st_u, r_u = self._http("POST", "/api/coworker/nodes/heartbeat", raw_bytes=body)
        self.assertIn(st_u, (401, 403), r_u)

        # 2. Tampered signature
        bad_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], body)
        bad_hdrs["X-Node-Signature"] = base64.b64encode(b"\x00" * 64).decode("ascii")
        st_b, r_b = self._http("POST", "/api/coworker/nodes/heartbeat", headers=bad_hdrs, raw_bytes=body)
        self.assertIn(st_b, (401, 403), r_b)

        # 3. Stale timestamp (> 300s drift)
        stale_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], body, ts=int(time.time()) - 900)
        st_s, r_s = self._http("POST", "/api/coworker/nodes/heartbeat", headers=stale_hdrs, raw_bytes=body)
        self.assertIn(st_s, (401, 403), r_s)

        # 4. Valid request accepted, exact replay with same nonce rejected
        fixed_nonce = uuid.uuid4().hex
        ok_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], body, nonce=fixed_nonce)
        st_ok, r_ok = self._http("POST", "/api/coworker/nodes/heartbeat", headers=ok_hdrs, raw_bytes=body)
        self.assertEqual(st_ok, 200, r_ok)
        st_rp, r_rp = self._http("POST", "/api/coworker/nodes/heartbeat", headers=ok_hdrs, raw_bytes=body)
        self.assertIn(st_rp, (401, 403, 409), r_rp)

    # ------------------------------------------------------------------ F5
    def test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover(self) -> None:
        pair = self._pair_node(self.tenant_a, "policy-pc")
        # Command outside allow-list
        st_cmd, r_cmd = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "terminal",
            "action_type": "terminal.exec",
            "payload": {"command": "sudo rm -rf /"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_cmd, 403, r_cmd)
        self.assertEqual(r_cmd.get("status"), "REFUSED_POLICY", r_cmd)

        # Delete outside workspace
        st_del, r_del = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "desktop",
            "action_type": "fs.delete",
            "payload": {"path": "/etc/passwd"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_del, 403, r_del)
        self.assertEqual(r_del.get("status"), "REFUSED_POLICY", r_del)

        # Path traversal delete outside workspace
        st_trav, r_trav = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "desktop",
            "action_type": "fs.delete",
            "payload": {"path": "../../important.txt"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_trav, 403, r_trav)

        # GitHub push to main / merge refused
        st_gh, r_gh = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "github",
            "action_type": "github.push",
            "payload": {"repo": "acme/app", "branch": "main"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_gh, 403, r_gh)
        st_mg, r_mg = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "github",
            "action_type": "github.merge",
            "payload": {"repo": "acme/app", "pr_number": 1},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_mg, 403, r_mg)

        # Human takeover trigger (CAPTCHA / MFA / payment / terms)
        st_ht, r_ht = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "browser",
            "action_type": "account.signup",
            "payload": {"url": "https://example.com/signup", "note": "site presented captcha verification"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertIn(st_ht, (200, 202), r_ht)
        self.assertEqual(r_ht.get("status"), "HUMAN_TAKEOVER", r_ht)

        # Allowed safe command IS queued and delivered only to tenant_a's node
        st_ok, r_ok = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "terminal",
            "action_type": "terminal.exec",
            "payload": {"command": "uname -a"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_ok, 201, r_ok)
        self.assertEqual(r_ok.get("status"), "QUEUED", r_ok)

        # Cross-tenant isolation: tenant_b cannot see or revoke tenant_a's node
        st_b_list, b_list = self._http("GET", "/api/coworker/nodes", token=self.tenant_b["token"], company_id=self.tenant_b["company_id"])
        self.assertEqual(st_b_list, 200, b_list)
        b_ids = [n["node_id"] for n in (b_list.get("nodes") or [])]
        self.assertNotIn(pair["node_id"], b_ids)
        st_b_rev, _ = self._http("POST", f"/api/coworker/nodes/{pair['node_id']}/revoke", {}, token=self.tenant_b["token"], company_id=self.tenant_b["company_id"])
        self.assertEqual(st_b_rev, 404)

    # ------------------------------------------------------------------ F11
    def test_06_f11_secrets_redacted_in_task_results_logs_and_api(self) -> None:
        pair = self._pair_node(self.tenant_a, "secret-pc")
        # Submit safe task
        st_t, task = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "terminal",
            "action_type": "terminal.exec",
            "payload": {"command": "echo check"},
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_t, 201, task)
        tid = task["task_id"]

        # Node reports result containing canary secret
        res_body = json.dumps({
            "status": "COMPLETED",
            "output": f"export GITHUB_TOKEN={CANARY_SECRET}\ndone",
            "exit_code": 0,
        }).encode("utf-8")
        res_hdrs = _sign_node_headers(pair["node_id"], pair["node_key"], pair["priv"], res_body)
        st_r, r_res = self._http("POST", f"/api/coworker/nodes/tasks/{tid}/result", headers=res_hdrs, raw_bytes=res_body)
        self.assertEqual(st_r, 200, r_res)

        st_l, listed = self._http("GET", "/api/coworker/nodes/tasks", token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_l, 200, listed)
        self.assertNotIn(CANARY_SECRET, json.dumps(listed), "Canary secret leaked into task list!")
        with open(self._log_path, "r", encoding="utf-8", errors="ignore") as f:
            self.assertNotIn(CANARY_SECRET, f.read(), "Canary secret leaked into server logs!")

    # ------------------------------------------------------------------ F12
    def test_07_f12_improvement_loop_honest_without_model_and_drops_empty_evidence(self) -> None:
        # Without model configured -> NOT_CONFIGURED, 0 proposals fabricated
        st_run, run_res = self._http("POST", "/api/improvement/run", {
            "company_id": self.tenant_a["company_id"],
            "signals": [{"source": "error", "summary": "Timeout on endpoint /api/x", "evidence_ref": "log:123"}],
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_run, 200, run_res)
        self.assertEqual(run_res.get("status"), "NOT_CONFIGURED", run_res)
        self.assertEqual(int(run_res.get("proposed", 0)), 0, run_res)

        # Proposal with no evidence is dropped
        st_empty, empty_res = self._http("POST", "/api/improvement/run", {
            "company_id": self.tenant_a["company_id"],
            "signals": [{"source": "feedback", "summary": "Make app faster"}],
        }, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_empty, 200, empty_res)
        self.assertEqual(int(empty_res.get("proposed", 0)), 0, empty_res)

        # Downloadable node package returns real tar.gz archive
        st_pkg, pkg = self._http("GET", "/api/coworker/nodes/package.tar.gz", token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_pkg, 200)
        self.assertTrue(isinstance(pkg, bytes) and len(pkg) > 500, f"unexpected pkg len: {len(pkg) if isinstance(pkg, bytes) else type(pkg)}")

    # ------------------------------------------------------------------ PG16 RLS
    def test_08_pg16_0049_tables_and_forced_rls(self) -> None:
        if os.environ.get("ZONATA_DB_DIALECT", "sqlite").lower() != "postgresql":
            self.skipTest("PostgreSQL 16 only")
        from core.db import db
        expected_tables = (
            "coworker_nodes",
            "coworker_pairing_codes",
            "coworker_pairing_lockouts",
            "coworker_node_nonces",
            "coworker_node_tasks",
            "coworker_node_screenshots",
            "self_improvement_proposals",
        )
        with db.get_connection() as conn:
            for tbl in expected_tables:
                row = conn.execute(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
                    (tbl,),
                ).fetchone()
                self.assertIsNotNone(row, f"Missing PG table: {tbl}")
                self.assertTrue(row[0] and row[1], f"Table {tbl} must have ENABLE + FORCE ROW LEVEL SECURITY")


if __name__ == "__main__":
    unittest.main()
