"""Step 11 Phase 1 acceptance tests — Sign up, log in, log out, sessions, passkeys, and people."""

import base64
import hashlib
import hmac
import http.cookiejar
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Step11Phase1AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from core.db import db
        from http.server import ThreadingHTTPServer
        import api_server

        cls.db = db
        cls.old_ga = os.environ.get("ZONATA_PUBLIC_GA_MODE")
        cls.old_pilot = os.environ.get("ZONATA_RESTRICTED_PILOT_MODE")
        os.environ["ZONATA_PUBLIC_GA_MODE"] = "1"
        os.environ["ZONATA_RESTRICTED_PILOT_MODE"] = "0"

        cls.port = _free_port()
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), api_server.RoboAssistantRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if cls.old_ga is None:
            os.environ.pop("ZONATA_PUBLIC_GA_MODE", None)
        else:
            os.environ["ZONATA_PUBLIC_GA_MODE"] = cls.old_ga
        if cls.old_pilot is None:
            os.environ.pop("ZONATA_RESTRICTED_PILOT_MODE", None)
        else:
            os.environ["ZONATA_RESTRICTED_PILOT_MODE"] = cls.old_pilot

    def setUp(self):
        from core.auth import RateLimiter
        RateLimiter._records.clear()
        with self.db.get_connection() as conn:
            conn.execute("DELETE FROM auth_rate_limits")
            conn.commit()

    def _request(self, method, path, data=None, token=None, headers=None, opener=None):
        url = f"{self.base_url}{path}"
        hdrs = dict(headers or {})
        raw = None
        if data is not None:
            raw = json.dumps(data).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=raw, method=method, headers=hdrs)
        op = opener or urllib.request.build_opener(_NoRedirectHandler())
        try:
            with op.open(req, timeout=10) as resp:
                txt = resp.read().decode("utf-8", errors="replace")
                return resp.status, (json.loads(txt) if txt.strip().startswith("{") else txt), resp.headers
        except urllib.error.HTTPError as err:
            txt = err.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(txt)
            except Exception:
                parsed = txt
            return err.code, parsed, err.headers

    def test_01_single_identity_authority_closes_unverified_bypasses(self):
        from core.auth import TenantManager, UserManager, UserRole
        from core.keycloak_idp import KeycloakIdPEngine
        from core.production_api import ProductionAPIHandler

        tenant = TenantManager.create_tenant("Auth Authority Corp", plan="ENTERPRISE")
        email = f"unauth_bypass_{uuid.uuid4().hex[:8]}@example.com"
        UserManager.create_user_with_credentials(
            tenant_id=tenant["tenant_id"],
            email=email,
            name="Bypass Victim",
            password="CorrectPassword#2026",
            role=UserRole.OWNER,
        )

        # ProductionAPIHandler must NOT mint tokens without verifying password or bootstrap secret
        handler = ProductionAPIHandler()
        status, _, body = handler.handle_request(
            "POST",
            "/api/auth/token",
            {},
            json.dumps({"tenant_id": tenant["tenant_id"], "email": email}).encode("utf-8"),
        )
        self.assertEqual(status, 401, f"Expected passwordless /api/auth/token rejection, got {status}: {body}")

        # Keycloak adapter must reject unsigned base64 tokens under strict identity mode
        old_strict = os.environ.get("ZONATA_STRICT_IDENTITY")
        os.environ["ZONATA_STRICT_IDENTITY"] = "1"
        try:
            unsigned_payload = _b64url_encode(json.dumps({"sub": "usr_evil", "exp": time.time() + 3600}).encode())
            unsigned_header = _b64url_encode(b'{"alg":"none"}')
            unsigned_jwt = f"{unsigned_header}.{unsigned_payload}."
            idp = KeycloakIdPEngine()
            res = idp.authenticate_token(unsigned_jwt)
            self.assertFalse(res.authenticated, "Unsigned JWT must fail closed under strict identity mode")
        finally:
            if old_strict is None:
                os.environ.pop("ZONATA_STRICT_IDENTITY", None)
            else:
                os.environ["ZONATA_STRICT_IDENTITY"] = old_strict

    def test_02_logout_revokes_token_and_cross_user_revoke_refused(self):
        email_a = f"usera_{uuid.uuid4().hex[:8]}@example.com"
        email_b = f"userb_{uuid.uuid4().hex[:8]}@example.com"
        st_a, reg_a, _ = self._request("POST", "/api/auth/register", {
            "name": "Owner A",
            "email": email_a,
            "password": "StrongPassword!123",
            "tenant_name": "Tenant A",
            "country": "IN",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "industry": "Manufacturing",
        })
        self.assertEqual(st_a, 201, reg_a)
        token_a = reg_a["token"]

        st_b, reg_b, _ = self._request("POST", "/api/auth/register", {
            "name": "Owner B",
            "email": email_b,
            "password": "StrongPassword!123",
            "tenant_name": "Tenant B",
        })
        self.assertEqual(st_b, 201, reg_b)
        token_b = reg_b["token"]
        token_b_id = json.loads(token_b.rsplit(".", 1)[0])["token_id"]

        # F11: User A attempting to revoke User B's token across tenants MUST be refused (403)
        st_rev, body_rev, _ = self._request(
            "POST", "/api/auth/revoke", {"token_id": token_b_id}, token=token_a
        )
        self.assertEqual(st_rev, 403, f"Cross-tenant revoke must be refused: {st_rev} {body_rev}")

        # User B's token must remain valid
        st_me_b, _, _ = self._request("GET", "/api/auth/me", token=token_b)
        self.assertEqual(st_me_b, 200)

        # User A calls /api/auth/logout -> token_a refused afterward
        st_out, _, _ = self._request("POST", "/api/auth/logout", {}, token=token_a)
        self.assertEqual(st_out, 200)
        st_after, _, _ = self._request("GET", "/api/auth/me", token=token_a)
        self.assertEqual(st_after, 401, "Token used after /api/auth/logout must be refused")

    def test_03_server_sessions_cookie_csrf_and_refresh_rotation_reuse(self):
        email = f"session_{uuid.uuid4().hex[:8]}@example.com"
        st, reg, _ = self._request("POST", "/api/auth/register", {
            "name": "Session User",
            "email": email,
            "password": "StrongPassword!123",
            "tenant_name": "Session Corp",
            "country": "GB",
            "currency": "GBP",
            "timezone": "Europe/London",
            "industry": "Logistics",
        })
        self.assertEqual(st, 201, reg)

        jar = http.cookiejar.CookieJar()
        cookie_opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar), _NoRedirectHandler()
        )
        st_login, login_body, _ = self._request(
            "POST",
            "/api/auth/login",
            {"email": email, "password": "StrongPassword!123"},
            opener=cookie_opener,
        )
        self.assertEqual(st_login, 200, login_body)
        cookies = {c.name: c for c in jar}
        self.assertIn("zonata_access_token", cookies)
        self.assertIn("zonata_refresh_token", cookies)
        self.assertIn("zonata_csrf_token", cookies)
        self.assertTrue(cookies["zonata_access_token"].has_nonstandard_attr("HttpOnly"))
        self.assertTrue(cookies["zonata_refresh_token"].has_nonstandard_attr("HttpOnly"))
        refresh_1 = cookies["zonata_refresh_token"].value
        csrf_1 = cookies["zonata_csrf_token"].value

        # Cookie-authenticated mutating request without X-CSRF-Token must fail closed (403)
        st_nocsrf, body_nocsrf, _ = self._request(
            "POST", "/api/auth/logout-all", {}, opener=cookie_opener
        )
        self.assertEqual(st_nocsrf, 403, f"Expected CSRF refusal, got {st_nocsrf}: {body_nocsrf}")

        # Session list returns active session
        st_list, list_body, _ = self._request("GET", "/api/auth/sessions", opener=cookie_opener)
        self.assertEqual(st_list, 200, list_body)
        self.assertGreaterEqual(len(list_body.get("sessions", [])), 1)

        # Rotate refresh token once -> succeeds
        st_ref, ref_body, _ = self._request(
            "POST",
            "/api/auth/refresh",
            {},
            headers={"X-CSRF-Token": csrf_1},
            opener=cookie_opener,
        )
        self.assertEqual(st_ref, 200, ref_body)
        cookies2 = {c.name: c for c in jar}
        refresh_2 = cookies2["zonata_refresh_token"].value
        self.assertNotEqual(refresh_1, refresh_2)

        # Replay OLD refresh_1 -> MUST revoke entire family/session (401)
        st_replay, replay_body, _ = self._request(
            "POST",
            "/api/auth/refresh",
            {"refresh_token": refresh_1},
            headers={"X-CSRF-Token": cookies2["zonata_csrf_token"].value},
            opener=cookie_opener,
        )
        self.assertEqual(st_replay, 401, f"Refresh reuse must be refused: {st_replay} {replay_body}")

        # Even refresh_2 must now fail because reuse triggered family revocation
        st_post_reuse, _, _ = self._request(
            "POST",
            "/api/auth/refresh",
            {"refresh_token": refresh_2},
            headers={"X-CSRF-Token": cookies2["zonata_csrf_token"].value},
        )
        self.assertEqual(st_post_reuse, 401)

    def test_04_email_verification_password_reset_and_anti_enumeration(self):
        email = f"verify_{uuid.uuid4().hex[:8]}@example.com"
        st, reg, _ = self._request("POST", "/api/auth/register", {
            "name": "Verify User",
            "email": email,
            "password": "OldPassword!123",
            "tenant_name": "Verify Org",
            "enforce_email_verification": True,
        })
        self.assertEqual(st, 201, reg)
        self.assertTrue(reg.get("requires_email_verification"))
        self.assertIsNone(reg.get("token"))

        # Unverified login must be refused
        st_unv, _, _ = self._request("POST", "/api/auth/login", {
            "email": email,
            "password": "OldPassword!123",
        })
        self.assertEqual(st_unv, 403)

        # Retrieve verification token from test-mode outbox (blocked in staging/production)
        st_box, box, _ = self._request("GET", f"/api/auth/test-outbox?email={email}")
        self.assertEqual(st_box, 200, box)
        verify_tok = [m["token"] for m in box["messages"] if m["token_type"] == "EMAIL_VERIFY"][-1]

        # First verify succeeds; second reuse fails (400)
        st_v1, v1_body, _ = self._request("POST", "/api/auth/verify-email", {"token": verify_tok})
        self.assertEqual(st_v1, 200, v1_body)
        st_v2, _, _ = self._request("POST", "/api/auth/verify-email", {"token": verify_tok})
        self.assertEqual(st_v2, 400)

        # Verified user logs in -> gets session
        st_l1, l1_body, _ = self._request("POST", "/api/auth/login", {
            "email": email,
            "password": "OldPassword!123",
        })
        self.assertEqual(st_l1, 200, l1_body)
        old_token = l1_body["token"]

        # Forgot password is anti-enumerating (same generic status/shape for nonexistent account)
        st_f1, f1_body, _ = self._request("POST", "/api/auth/forgot-password", {"email": email})
        st_f2, f2_body, _ = self._request("POST", "/api/auth/forgot-password", {"email": "nobody@nonexistent.example"})
        self.assertEqual(st_f1, 200)
        self.assertEqual(st_f2, 200)
        self.assertEqual(f1_body.get("message"), f2_body.get("message"))

        st_box2, box2, _ = self._request("GET", f"/api/auth/test-outbox?email={email}")
        self.assertEqual(st_box2, 200)
        reset_tok = [m["token"] for m in box2["messages"] if m["token_type"] == "PASSWORD_RESET"][-1]

        # Reset password once -> works, invalidates old sessions, blocks token reuse
        st_r1, _, _ = self._request("POST", "/api/auth/reset-password", {
            "token": reset_tok,
            "new_password": "NewPassword!456",
        })
        self.assertEqual(st_r1, 200)
        st_r2, _, _ = self._request("POST", "/api/auth/reset-password", {
            "token": reset_tok,
            "new_password": "AnotherPassword!789",
        })
        self.assertEqual(st_r2, 400)

        st_old_me, _, _ = self._request("GET", "/api/auth/me", token=old_token)
        self.assertEqual(st_old_me, 401, "Existing session must be revoked after password reset")

        st_l2, _, _ = self._request("POST", "/api/auth/login", {
            "email": email,
            "password": "NewPassword!456",
        })
        self.assertEqual(st_l2, 200)

    def test_05_two_step_signin_and_es256_passkey_flow(self):
        from core.two_step import code_at

        email = f"mfa_pk_{uuid.uuid4().hex[:8]}@example.com"
        st, reg, _ = self._request("POST", "/api/auth/register", {
            "name": "Passkey Owner",
            "email": email,
            "password": "StrongPassword!123",
            "tenant_name": "Passkey Corp",
        })
        self.assertEqual(st, 201, reg)
        tok = reg["token"]

        # Register real ES256 P-256 passkey credential
        priv = ec.generate_private_key(ec.SECP256R1())
        spki_der = priv.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        cred_id = _b64url_encode(os.urandom(32))

        st_opt, opt, _ = self._request("POST", "/api/auth/passkey/register/options", {}, token=tok)
        self.assertEqual(st_opt, 200, opt)
        challenge_b64 = opt["challenge"]
        client_data = json.dumps({
            "type": "webauthn.create",
            "challenge": challenge_b64,
            "origin": "http://127.0.0.1",
        }).encode("utf-8")
        rp_hash = hashlib.sha256(opt["rp"]["id"].encode("utf-8")).digest()
        auth_data = rp_hash + b"\x05" + struct.pack(">I", 1)

        st_pver, pver, _ = self._request("POST", "/api/auth/passkey/register/verify", {
            "challenge_id": opt["challenge_id"],
            "credential_id": cred_id,
            "public_key_spki_b64": base64.b64encode(spki_der).decode("ascii"),
            "client_data_json_b64": _b64url_encode(client_data),
            "authenticator_data_b64": _b64url_encode(auth_data),
            "label": "Test YubiKey",
        }, token=tok)
        self.assertEqual(st_pver, 201, pver)

        # Passkey login succeeds with real ECDSA signature + increasing sign_count
        st_lopt, lopt, _ = self._request("POST", "/api/auth/passkey/login/options", {"email": email})
        self.assertEqual(st_lopt, 200, lopt)
        l_client = json.dumps({
            "type": "webauthn.get",
            "challenge": lopt["challenge"],
            "origin": "http://127.0.0.1",
        }).encode("utf-8")
        l_auth = rp_hash + b"\x05" + struct.pack(">I", 2)
        signed_msg = l_auth + hashlib.sha256(l_client).digest()
        sig_der = priv.sign(signed_msg, ec.ECDSA(hashes.SHA256()))

        st_lver, lver, _ = self._request("POST", "/api/auth/passkey/login/verify", {
            "challenge_id": lopt["challenge_id"],
            "credential_id": cred_id,
            "client_data_json_b64": _b64url_encode(l_client),
            "authenticator_data_b64": _b64url_encode(l_auth),
            "signature_b64": _b64url_encode(sig_der),
        })
        self.assertEqual(st_lver, 200, lver)
        self.assertIn("token", lver)

        # Cloned / regressed sign_count (<= 2) MUST be rejected
        st_lopt2, lopt2, _ = self._request("POST", "/api/auth/passkey/login/options", {"email": email})
        self.assertEqual(st_lopt2, 200)
        l_client2 = json.dumps({
            "type": "webauthn.get",
            "challenge": lopt2["challenge"],
            "origin": "http://127.0.0.1",
        }).encode("utf-8")
        l_auth_cloned = rp_hash + b"\x05" + struct.pack(">I", 2)
        sig_cloned = priv.sign(l_auth_cloned + hashlib.sha256(l_client2).digest(), ec.ECDSA(hashes.SHA256()))
        st_cloned, _, _ = self._request("POST", "/api/auth/passkey/login/verify", {
            "challenge_id": lopt2["challenge_id"],
            "credential_id": cred_id,
            "client_data_json_b64": _b64url_encode(l_client2),
            "authenticator_data_b64": _b64url_encode(l_auth_cloned),
            "signature_b64": _b64url_encode(sig_cloned),
        })
        self.assertEqual(st_cloned, 401)

        # Enable Two-Step TOTP and verify two-step login gate
        st_setup, setup_body, _ = self._request(
            "POST", "/api/auth/two-step/setup", {"password": "StrongPassword!123"}, token=tok
        )
        self.assertEqual(st_setup, 200, setup_body)
        secret = setup_body["secret"]
        st_en, _, _ = self._request(
            "POST",
            "/api/auth/two-step/enable",
            {"code": code_at(secret), "password": "StrongPassword!123"},
            token=tok,
        )
        self.assertEqual(st_en, 200)

        st_mfa_login, mfa_login, _ = self._request("POST", "/api/auth/login", {
            "email": email,
            "password": "StrongPassword!123",
        })
        self.assertEqual(st_mfa_login, 200)
        self.assertTrue(mfa_login.get("requires_two_step"))
        challenge_tok = mfa_login["challenge_token"]

        # Using two-step challenge_token on protected API must fail (401)
        st_cheat, _, _ = self._request("GET", "/api/auth/me", token=challenge_tok)
        self.assertEqual(st_cheat, 401)

        # Completing with valid TOTP grants session
        st_comp, comp_body, _ = self._request("POST", "/api/auth/two-step/complete", {
            "challenge_token": challenge_tok,
            "code": code_at(secret, time.time() + 30),
        })
        self.assertEqual(st_comp, 200, comp_body)
        self.assertIn("token", comp_body)

    def test_06_registration_metadata_invitations_principals_oauth_csrf_and_delete(self):
        email = f"org_{uuid.uuid4().hex[:8]}@example.com"
        st, reg, _ = self._request("POST", "/api/auth/register", {
            "name": "Global Founder",
            "email": email,
            "password": "StrongPassword!123",
            "tenant_name": "Euro FinTech GmbH",
            "country": "DE",
            "currency": "EUR",
            "timezone": "Europe/Berlin",
            "industry": "FinTech & Payments",
        })
        self.assertEqual(st, 201, reg)
        tok = reg["token"]
        cid = reg["user"]["company_id"]

        with self.db.get_connection() as conn:
            row = conn.execute("SELECT country, currency, timezone, industry FROM companies WHERE company_id = ?", (cid,)).fetchone()
        self.assertEqual(dict(row), {
            "country": "DE",
            "currency": "EUR",
            "timezone": "Europe/Berlin",
            "industry": "FinTech & Payments",
        })

        # Non-owner invite & AI employee interactive login blocked; valid human invite works
        st_bad_inv, _, _ = self._request("POST", "/api/auth/invitations", {
            "email": "bot@example.com",
            "role": "SYSTEM_AGENT",
        }, token=tok)
        self.assertEqual(st_bad_inv, 400)

        inv_email = f"teammate_{uuid.uuid4().hex[:8]}@example.com"
        st_inv, inv_body, _ = self._request("POST", "/api/auth/invitations", {
            "email": inv_email,
            "role": "OPERATOR",
        }, token=tok)
        self.assertEqual(st_inv, 201, inv_body)

        st_acc, acc_body, _ = self._request("POST", "/api/auth/invitations/accept", {
            "token": inv_body["invite_token"],
            "name": "Teammate One",
            "password": "TeammatePassword!123",
        })
        self.assertEqual(st_acc, 201, acc_body)
        teammate_tok = acc_body["token"]
        owner_tok_id = json.loads(tok.rsplit(".", 1)[0])["token_id"]

        # F11 same-tenant privilege check: OPERATOR cannot revoke OWNER's token (403)
        st_op_rev, _, _ = self._request(
            "POST", "/api/auth/revoke", {"token_id": owner_tok_id}, token=teammate_tok
        )
        self.assertEqual(st_op_rev, 403)

        # Google OAuth callback without valid CSRF state MUST fail closed (not issue session)
        old_gid = os.environ.get("GOOGLE_CLIENT_ID")
        old_gsec = os.environ.get("GOOGLE_CLIENT_SECRET")
        os.environ["GOOGLE_CLIENT_ID"] = "dummy-client-id"
        os.environ["GOOGLE_CLIENT_SECRET"] = "dummy-client-secret"
        try:
            st_cb, body_cb, hdrs_cb = self._request(
                "GET", "/api/auth/oauth/google/callback?code=fake_code&state=forged_state"
            )
            self.assertEqual(st_cb, 403, f"Forged OAuth state must return 403, got {st_cb}: {body_cb} {hdrs_cb}")
        finally:
            if old_gid is None:
                os.environ.pop("GOOGLE_CLIENT_ID", None)
            else:
                os.environ["GOOGLE_CLIENT_ID"] = old_gid
            if old_gsec is None:
                os.environ.pop("GOOGLE_CLIENT_SECRET", None)
            else:
                os.environ["GOOGLE_CLIENT_SECRET"] = old_gsec

        # Account export & governed deletion
        st_exp, exp_body, _ = self._request("GET", "/api/auth/account/export", token=tok)
        self.assertEqual(st_exp, 200, exp_body)
        self.assertEqual(exp_body["user"]["email"], email)

        st_del, del_body, _ = self._request("POST", "/api/auth/account/delete", {
            "confirm_password": "StrongPassword!123",
        }, token=tok)
        self.assertEqual(st_del, 200, del_body)

        st_after_del, _, _ = self._request("GET", "/api/auth/me", token=tok)
        self.assertEqual(st_after_del, 401)

    def test_07_browser_e2e_desktop_and_phone_and_migration_rollback(self):
        import sqlite3
        # Test Phase 1 additive migration apply + rollback cleanly on isolated SQLite DB
        mig_up = os.path.join(ROOT, "migrations", "common", "0038_step11_p1_identity_sessions.sql")
        mig_dn = os.path.join(ROOT, "migrations", "common", "0038_step11_p1_identity_sessions.down.sql")
        self.assertTrue(os.path.exists(mig_up), f"Missing migration {mig_up}")
        self.assertTrue(os.path.exists(mig_dn), f"Missing rollback {mig_dn}")
        with tempfile.TemporaryDirectory() as tmpd:
            tmp_db = sqlite3.connect(os.path.join(tmpd, "mig_check.db"))
            with open(mig_up, "r", encoding="utf-8") as f:
                tmp_db.executescript(f.read())
            tables_up = {r[0] for r in tmp_db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for t in ("auth_sessions", "auth_token_owners", "auth_verification_tokens", "user_passkeys", "auth_webauthn_challenges", "tenant_invitations", "oauth_state_nonces"):
                self.assertIn(t, tables_up)
            with open(mig_dn, "r", encoding="utf-8") as f:
                tmp_db.executescript(f.read())
            tables_dn = {r[0] for r in tmp_db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for t in ("auth_sessions", "auth_token_owners", "auth_verification_tokens", "user_passkeys", "auth_webauthn_challenges", "tenant_invitations", "oauth_state_nonces"):
                self.assertNotIn(t, tables_dn)
            tmp_db.close()

        # Browser E2E: sign up -> verify -> log in -> create company -> log out on desktop and phone
        js_script = os.path.join(ROOT, "tests", "step11_p1_browser_auth.js")
        proc = subprocess.run(
            ["node", js_script],
            cwd=ROOT,
            env=dict(os.environ, ZONATA_E2E_BASE_URL=self.base_url),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Browser E2E failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )

    def test_08_brute_force_lockout_and_session_fixation_defense(self):
        email = f"bf_{uuid.uuid4().hex[:8]}@example.com"
        st, reg, _ = self._request("POST", "/api/auth/register", {
            "name": "Brute Target",
            "email": email,
            "password": "RealSecretPassword!123",
            "tenant_name": "Defense Corp",
        })
        self.assertEqual(st, 201, reg)

        # 1. Brute-force: 5 failed password attempts trigger temporary account lock
        for _ in range(5):
            st_bad, bad_body, _ = self._request("POST", "/api/auth/login", {
                "email": email,
                "password": "WrongPassword999!",
            })
            self.assertEqual(st_bad, 401, bad_body)

        st_locked, locked_body, _ = self._request("POST", "/api/auth/login", {
            "email": email,
            "password": "RealSecretPassword!123",
        })
        self.assertIn(st_locked, (401, 429), locked_body)
        from core.auth import UserManager
        ok_cred, _, lock_msg = UserManager.authenticate_user(email, "RealSecretPassword!123")
        self.assertFalse(ok_cred)
        self.assertIn("locked", lock_msg.lower())

        # 2. Session-fixation: pre-supplied bogus access/session cookie is ignored and rotated on fresh login
        email2 = f"fix_{uuid.uuid4().hex[:8]}@example.com"
        st2, reg2, _ = self._request("POST", "/api/auth/register", {
            "name": "Fixation Check",
            "email": email2,
            "password": "RealSecretPassword!123",
            "tenant_name": "Fixation Corp",
        })
        self.assertEqual(st2, 201, reg2)
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirectHandler())
        st_l, body_l, _ = self._request(
            "POST",
            "/api/auth/login",
            {"email": email2, "password": "RealSecretPassword!123"},
            headers={"Cookie": "zonata_access_token=attacker_fixed_token; zonata_csrf_token=attacker_csrf"},
            opener=op,
        )
        self.assertEqual(st_l, 200, body_l)
        self.assertNotEqual(body_l["token"], "attacker_fixed_token")
        cookies = {c.name: c.value for c in jar}
        self.assertNotEqual(cookies.get("zonata_csrf_token"), "attacker_csrf")

        # 3. Security hardening checks: fail-closed unknown session, unsigned /api/auth/refresh CSRF, evil WebAuthn origin, /api/keycloak/revoke isolation
        from core.auth import SessionManager
        self.assertFalse(SessionManager.is_session_active("sess_does_not_exist"))

        st_bad_ref, _, _ = self._request(
            "POST",
            "/api/auth/refresh",
            {},
            headers={"X-CSRF-Token": "unsigned_random_csrf"},
            opener=op,
        )
        self.assertEqual(st_bad_ref, 403, "Cookie refresh without session-bound HMAC CSRF must fail 403")

        st_kc_cross, _, _ = self._request(
            "POST",
            "/api/keycloak/revoke",
            {"session_id": "sess_victim_other_tenant"},
            token=body_l["token"],
        )
        self.assertIn(st_kc_cross, (403, 404))

        # WebAuthn lookalike subdomain origin must be rejected (403)
        st_opt_evil, opt_evil, _ = self._request("POST", "/api/auth/passkey/register/options", {}, token=body_l["token"])
        self.assertEqual(st_opt_evil, 200)
        evil_client = json.dumps({
            "type": "webauthn.create",
            "challenge": opt_evil["challenge"],
            "origin": "http://127.0.0.1.attacker.com",
        }).encode("utf-8")
        st_evil_pk, _, _ = self._request("POST", "/api/auth/passkey/register/verify", {
            "challenge_id": opt_evil["challenge_id"],
            "credential_id": _b64url_encode(os.urandom(16)),
            "public_key_spki_b64": _b64url_encode(b"dummy"),
            "client_data_json_b64": _b64url_encode(evil_client),
            "authenticator_data_b64": _b64url_encode(hashlib.sha256(b"127.0.0.1").digest() + b"\x05" + struct.pack(">I", 1)),
        }, token=body_l["token"])
        self.assertEqual(st_evil_pk, 403)


if __name__ == "__main__":
    unittest.main()
