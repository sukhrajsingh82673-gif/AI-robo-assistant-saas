"""fix-074: honest enforcement labelling and company export under settings outage."""

import os
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.auth import TenantManager, UserManager, UserRole
from core.db import configure_isolated_test_db, db

_ORIG_DB = None
_TMP = None
_ORIG_EXPORT_DIR = None


def setUpModule():
    global _ORIG_DB, _TMP, _ORIG_EXPORT_DIR
    _ORIG_DB = db.db_path
    _TMP = tempfile.TemporaryDirectory()
    configure_isolated_test_db(os.path.join(_TMP.name, "fix074_test.db"))
    _ORIG_EXPORT_DIR = os.environ.get("ZONATA_COMPANY_EXPORT_DIR")
    os.environ["ZONATA_COMPANY_EXPORT_DIR"] = os.path.join(_TMP.name, "exports")


def tearDownModule():
    global _ORIG_DB, _TMP, _ORIG_EXPORT_DIR
    if _ORIG_EXPORT_DIR is None:
        os.environ.pop("ZONATA_COMPANY_EXPORT_DIR", None)
    else:
        os.environ["ZONATA_COMPANY_EXPORT_DIR"] = _ORIG_EXPORT_DIR
    if _ORIG_DB:
        db.set_db_path(_ORIG_DB)
        os.environ["ZONATA_DB_PATH"] = _ORIG_DB
    if _TMP:
        _TMP.cleanup()


from core.company_setup import CompanySetupService
from core.company_setup.api import company_setup_api
from core.company_setup.permissions import Principal
from core.settings.registry import settings_registry
from core.settings.truth import BEHAVIOUR_TESTED_BY


class SettingsTruthTest(unittest.TestCase):
    def test_enforced_tested_labels_require_registered_behaviour_tests(self):
        report = settings_registry.enforcement_report(verify_symbols=True)
        summary = report["summary"]
        tested_entries = [entry for entry in report["entries"] if entry["status"] == "ENFORCED_TESTED"]
        tested_keys = {entry["key"] for entry in tested_entries}

        self.assertEqual(tested_keys, set(BEHAVIOUR_TESTED_BY))
        self.assertEqual(summary["enforced_tested_count"], len(tested_keys))
        for key, reference in BEHAVIOUR_TESTED_BY.items():
            definition = settings_registry.get(key)
            self.assertIsNotNone(definition, f"Unknown behaviour-tested setting {key}")
            self.assertTrue(definition.enforced_by, f"{key} has no enforcer")
            self.assertFalse(definition.locked_by_platform, f"{key} is platform-locked")
            self.assertNotEqual(definition.status.value, "action")
            self.assertNotEqual(definition.status.value, "hidden")
            path, separator, test_name = reference.partition("::")
            self.assertTrue(separator, f"Malformed behaviour test reference for {key}")
            full_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), path)
            self.assertTrue(os.path.isfile(full_path), f"Missing test file {path} for {key}")
            with open(full_path, "r", encoding="utf-8") as handle:
                source = handle.read()
            self.assertIn(f"def {test_name}", source, f"Missing test {test_name} for {key}")
        for entry in tested_entries:
            self.assertTrue(entry["behavior_tested"])
            self.assertEqual(entry["behavior_test"], BEHAVIOUR_TESTED_BY[entry["key"]])

        self.assertEqual(
            summary["enforced_tested_count"] + summary["wired_not_tested_count"],
            report["enforced_tested"] + report["wired_not_tested"],
        )
        self.assertEqual(
            report["enforced"],
            report["enforced_tested"] + report["wired_not_tested"] + report["locked_by_platform"],
        )
        self.assertEqual(
            report["total"],
            report["enforced_tested"]
            + report["wired_not_tested"]
            + report["not_applied"]
            + report["action"]
            + report["hidden"]
            + report["locked_by_platform"],
        )
        for bucket in list(report["by_section"].values()) + list(report["by_category"].values()):
            self.assertEqual(
                bucket["total"],
                bucket["enforced_tested"]
                + bucket["wired_not_tested"]
                + bucket["not_applied"]
                + bucket["action"]
                + bucket["hidden"]
                + bucket["locked_by_platform"],
            )


class CompanyExportSettingsOutageTest(unittest.TestCase):
    def test_company_export_succeeds_when_settings_lookup_raises(self):
        suffix = uuid.uuid4().hex[:8]
        tenant = TenantManager.create_tenant(f"Fix074 Tenant {suffix}")
        tenant_id = tenant["tenant_id"]
        owner = UserManager.create_user_with_credentials(
            tenant_id,
            f"fix074_owner_{suffix}@example.test",
            "Owner",
            "correct horse battery",
            UserRole.OWNER,
        )
        service = CompanySetupService(tenant_id)
        original_mfa = service._mfa_required
        service._mfa_required = lambda company_id: False
        principal = Principal(owner["user_id"], tenant_id, UserRole.OWNER)
        try:
            company = service.create_company(
                principal,
                {
                    "type": "NEW",
                    "name": f"Fix074 Export Co {suffix}",
                    "title": "Export outage test",
                    "description": "Company setup export under settings outage.",
                    "owner": {"name": "Owner", "email": owner["email"], "role": "Founder"},
                    "country": "IN",
                    "industry": "Software",
                },
            )
            service.request_deletion(principal, company["id"])
            service.confirm_delete_name(principal, company["id"], company["name"])
            result = service.confirm_delete_identity(
                principal, company["id"], password="correct horse battery"
            )
            self.assertIn(result["export"]["status"], ("READY", "EMAILED"))

            auth_ctx = {
                "user_id": principal.user_id,
                "tenant_id": principal.tenant_id,
                "role": principal.role,
                "company_id": principal.company_id,
                "principal_type": principal.principal_type,
            }
            with patch(
                "core.settings.service.settings_v2_service.resolver.resolve",
                side_effect=RuntimeError("settings database unavailable"),
            ), patch(
                "core.settings_service.settings_service.get_effective_setting",
                side_effect=RuntimeError("settings database unavailable"),
            ):
                status, payload = company_setup_api.handle(
                    "GET",
                    f"/api/v1/companies/{company['id']}/export",
                    {},
                    {},
                    auth_ctx,
                )
            self.assertEqual(status, 200, payload)
            self.assertGreater(len(payload.get("__file__", b"")), 500)
            self.assertIn(payload.get("content_type"), ("application/pdf", "application/zip"))
        finally:
            service._mfa_required = original_mfa


if __name__ == "__main__":
    unittest.main()
