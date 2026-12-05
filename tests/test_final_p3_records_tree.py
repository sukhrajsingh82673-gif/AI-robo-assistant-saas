"""Final Phase 3 — Records folder tree, filing and retention."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.db import configure_isolated_test_db, db
from core.records_tree import build_tree, folder_id, records_in_folder, retention_years
from core.enterprise_records import EnterpriseRecordsEngine

_ORIG = None
_TMP = None


def setUpModule():
    global _ORIG, _TMP
    _ORIG = db.db_path
    _TMP = tempfile.TemporaryDirectory()
    configure_isolated_test_db(os.path.join(_TMP.name, "p3_records.db"))


def tearDownModule():
    global _ORIG, _TMP
    if _ORIG:
        db.set_db_path(_ORIG)
        os.environ["ZONATA_DB_PATH"] = _ORIG
    if _TMP:
        _TMP.cleanup()


RECORDS = [
    {"department": "Finance", "record_type": "INVOICE", "amount": 100.0},
    {"department": "Finance", "record_type": "INVOICE", "amount": 50.5},
    {"department": "Finance", "record_type": "EXPENSE", "amount": 10.0},
    {"department": "People", "record_type": "EMPLOYEE", "amount": 0.0},
]


class PureTreeTest(unittest.TestCase):
    def test_tree_groups_by_department_then_type(self):
        tree = build_tree(RECORDS)
        self.assertEqual([n["name"] for n in tree], ["Finance", "People"])
        finance = tree[0]
        self.assertEqual(finance["id"], "dept:Finance")
        self.assertEqual(finance["count"], 3)
        self.assertEqual(round(finance["amount"], 2), 160.5)
        self.assertEqual([c["name"] for c in finance["children"]], ["Expense", "Invoice"])
        invoice = finance["children"][1]
        self.assertEqual(invoice["id"], "dept:Finance/type:INVOICE")
        self.assertEqual(invoice["count"], 2)
        self.assertEqual(round(invoice["amount"], 2), 150.5)

    def test_retention_is_attached(self):
        tree = build_tree(RECORDS)
        finance = {c["name"]: c for c in tree[0]["children"]}
        self.assertEqual(finance["Invoice"]["retention_years"], 7)
        self.assertEqual(retention_years("UNKNOWN"), 3)

    def test_folder_filter_department_and_leaf(self):
        by_dept = records_in_folder(RECORDS, folder_id("Finance"))
        self.assertEqual(len(by_dept), 3)
        leaf = records_in_folder(RECORDS, folder_id("Finance", "INVOICE"))
        self.assertEqual(len(leaf), 2)
        self.assertEqual(records_in_folder(RECORDS, ""), RECORDS)


class EngineTreeTest(unittest.TestCase):
    def test_engine_tree_filters_and_isolates_tenants(self):
        engine = EnterpriseRecordsEngine("tnt_p3")
        for i, record in enumerate(RECORDS):
            engine.create_record(dict(record, company_id="comp_p3", title=f"Record {i}"))

        tree = engine.folder_tree(company_id="comp_p3")
        self.assertEqual(tree["total"], 4)
        folder = engine.list_folder(company_id="comp_p3", folder="dept:Finance/type:INVOICE")
        self.assertEqual(folder["total"], 2)
        dept = engine.list_folder(company_id="comp_p3", folder="dept:Finance")
        self.assertEqual(dept["total"], 3)

        other = EnterpriseRecordsEngine("tnt_p3_other")
        self.assertEqual(other.folder_tree(company_id="comp_p3")["total"], 0)


if __name__ == "__main__":
    unittest.main()
