"""Final Phase 2 — sleep-safe external tick and free-tier guard."""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from core.db import configure_isolated_test_db, db
from core.free_tier_guard import FreeTierLimitExceeded, check_free_tier, enforce


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


TOKEN = "p2-tick-token"


class FreeTierGuardTest(unittest.TestCase):
    def test_free_profile_limits_and_enforcement(self):
        payload = check_free_tier("free")
        self.assertEqual(payload["profile"], "free")
        self.assertTrue(payload["enforced"])
        self.assertEqual(payload["limits"]["max_concurrent_ticks"], 1)
        with self.assertRaises(FreeTierLimitExceeded):
            enforce("max_request_body_mb", 11, profile="free")
        enforce("max_request_body_mb", 11, profile="paid")

    def test_unknown_profile_falls_back_to_free(self):
        old = os.environ.get("ZONATA_PROFILE")
        os.environ["ZONATA_PROFILE"] = "enterprise-ish"
        try:
            self.assertEqual(check_free_tier()["profile"], "free")
        finally:
            if old is None:
                os.environ.pop("ZONATA_PROFILE", None)
            else:
                os.environ["ZONATA_PROFILE"] = old


class InternalTickTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.orig_db = db.db_path
        configure_isolated_test_db(os.path.join(cls.tmp.name, "p2_tick.db"))
        os.environ["INTERNAL_TICK_TOKEN"] = TOKEN
        os.environ["ZONATA_PROFILE"] = "free"

        from api_server import RoboAssistantRequestHandler, ThreadedHTTPServer

        cls.port = get_free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.server = ThreadedHTTPServer(("127.0.0.1", cls.port), RoboAssistantRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(1.0)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.shutdown()
            cls.server.server_close()
        except Exception:
            pass
        os.environ.pop("INTERNAL_TICK_TOKEN", None)
        os.environ.pop("ZONATA_PROFILE", None)
        db.set_db_path(cls.orig_db)
        cls.tmp.cleanup()

    def _post(self, headers=None):
        req = urllib.request.Request(
            f"{self.base}/internal/tick",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_missing_or_wrong_token_is_forbidden(self):
        status, body = self._post()
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "INTERNAL_TICK_FORBIDDEN")
        status, body = self._post({"X-Internal-Tick-Token": "wrong"})
        self.assertEqual(status, 403)

    def test_valid_token_runs_one_durable_tick(self):
        status, body = self._post({"X-Internal-Tick-Token": TOKEN})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "OK")
        self.assertEqual(body["profile"], "free")
        self.assertIn("tick", body["report"])

    def test_unconfigured_token_is_honest(self):
        os.environ.pop("INTERNAL_TICK_TOKEN", None)
        try:
            status, body = self._post({"X-Internal-Tick-Token": TOKEN})
            self.assertEqual(status, 503)
            self.assertEqual(body["code"], "INTERNAL_TICK_NOT_CONFIGURED")
        finally:
            os.environ["INTERNAL_TICK_TOKEN"] = TOKEN

    def test_readyz_reports_free_tier(self):
        with urllib.request.urlopen(f"{self.base}/readyz", timeout=60) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(payload["free_tier"]["profile"], "free")
