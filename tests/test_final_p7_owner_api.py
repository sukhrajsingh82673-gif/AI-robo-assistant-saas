"""Final Phase 7 — /api/owner/* cash, decisions and autonomy views."""

from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from core.db import configure_isolated_test_db, db
from core.cockpit.service import OwnerCockpit

_ORIG = None
_TMP = None


def setUpModule():
    global _ORIG, _TMP
    _ORIG = db.db_path
    _TMP = tempfile.TemporaryDirectory()
    configure_isolated_test_db(os.path.join(_TMP.name, "p7_owner.db"))


def tearDownModule():
    global _ORIG, _TMP
    if _ORIG:
        db.set_db_path(_ORIG)
        os.environ["ZONATA_DB_PATH"] = _ORIG
    if _TMP:
        _TMP.cleanup()


class OwnerViewTest(unittest.TestCase):
    def setUp(self):
        self.cockpit = OwnerCockpit(tenant_id="tnt_p7", company_id="cmp_p7")

    def test_cash_view_has_money_keys(self):
        view = self.cockpit.owner_view("cash")
        for key in ("cash", "revenue", "expenses", "profit", "forecast_next_30d", "currency"):
            self.assertIn(key, view)
        self.assertIn("snapshot_id", view)

    def test_decisions_view(self):
        view = self.cockpit.owner_view("decisions")
        self.assertIsInstance(view["decisions"], list)
        self.assertIn("open_decisions", view)

    def test_autonomy_view_keeps_owner_controls(self):
        view = self.cockpit.owner_view("autonomy")
        self.assertTrue(view["controls"]["spend_requires_owner"])
        self.assertTrue(view["controls"]["irreversible_actions_require_owner"])
        self.assertTrue(view["controls"]["human_takeover_available"])

    def test_unknown_view_is_rejected(self):
        with self.assertRaises(KeyError):
            self.cockpit.owner_view("nonsense")


class OwnerRouteWiringTest(unittest.TestCase):
    def test_owner_routes_are_wired(self):
        source = (REPO_ROOT / "api_server.py").read_text(encoding="utf-8")
        self.assertIn('path.startswith("/api/owner/")', source)
        self.assertIn("owner_view", source)
        self.assertIn("UNKNOWN_OWNER_VIEW", source)

    def test_owner_screen_is_wired(self):
        app = (REPO_ROOT / "web" / "app.js").read_text(encoding="utf-8")
        index = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
        screen = (REPO_ROOT / "web" / "owner_cockpit_workspace.js").read_text(encoding="utf-8")
        self.assertIn("OwnerCockpitWorkspace", app)
        self.assertIn("owner_cockpit_workspace.js", index)
        self.assertIn("/api/owner/cash", screen)
        self.assertIn("/api/owner/autonomy", screen)


if __name__ == "__main__":
    unittest.main()
