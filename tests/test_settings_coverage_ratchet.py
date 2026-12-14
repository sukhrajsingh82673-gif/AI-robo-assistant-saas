"""CI ratchet guard for Prompt 03b Settings Control Centre coverage matrix."""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.settings.registry import NOT_APPLIED_BASELINE_MAX, settings_registry


class TestSettingsCoverageRatchet(unittest.TestCase):
    def test_01_all_enforcer_symbols_resolve_and_ratchet_holds(self) -> None:
        report = settings_registry.enforcement_report(verify_symbols=True)
        summary = report["summary"]
        self.assertEqual(summary["broken"], [], f"Broken enforcer symbols: {summary['broken']}")
        self.assertLessEqual(
            report["not_applied"],
            NOT_APPLIED_BASELINE_MAX,
            f"NOT_APPLIED count grew from {NOT_APPLIED_BASELINE_MAX} to {report['not_applied']} without recorded justification!",
        )
        self.assertGreaterEqual(report["locked_by_platform"], 6)

    def test_02_every_unapplied_setting_has_documented_target_prompt(self) -> None:
        report = settings_registry.enforcement_report(verify_symbols=False)
        for item in report["not_applied_items"]:
            self.assertIn(
                item.get("waiting_on_prompt"),
                ("Prompt 04", "Prompt 05", "Prompt 06"),
                f"NOT_APPLIED setting {item['key']} missing waiting_on_prompt",
            )
            self.assertTrue(
                str(item.get("waiting_reason") or "").strip(),
                f"NOT_APPLIED setting {item['key']} missing waiting_reason",
            )

    def test_03_section_and_category_breakdowns_sum_to_total(self) -> None:
        report = settings_registry.enforcement_report(verify_symbols=False)
        sec_total = sum(v["total"] for v in report["by_section"].values())
        cat_total = sum(v["total"] for v in report["by_category"].values())
        self.assertEqual(sec_total, report["total"])
        self.assertEqual(cat_total, report["total"])


if __name__ == "__main__":
    unittest.main()
