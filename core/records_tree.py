"""Records folder tree.

Records already carry a department and a record type. D7 asks for Records to be
the main-nav folder tree, so the tree is derived from those two fields instead of
copying records into a second store.

Folder ids are stable strings: ``dept:Finance`` for a department and
``dept:Finance/type:INVOICE`` for a leaf.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

RETENTION_YEARS = {
    "AUDIT": 7,
    "JOURNAL": 7,
    "INVOICE": 7,
    "PURCHASE_ORDER": 7,
    "SALES_ORDER": 7,
    "EXPENSE": 7,
    "EMPLOYEE": 3,
    "CUSTOMER": 3,
    "VENDOR": 3,
    "INVENTORY": 3,
    "PAYMENT": 7,
    "REVENUE": 7,
    "DECISION": 3,
}
DEFAULT_RETENTION_YEARS = 3


def retention_years(record_type: str) -> int:
    return RETENTION_YEARS.get(str(record_type or "").upper(), DEFAULT_RETENTION_YEARS)


def folder_id(department: Optional[str], record_type: Optional[str] = None) -> str:
    dept = str(department or "Unfiled").strip() or "Unfiled"
    base = f"dept:{dept}"
    if record_type:
        rtype = str(record_type).strip().upper() or "OTHER"
        return f"{base}/type:{rtype}"
    return base


def build_tree(records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    departments: Dict[str, Dict[str, Any]] = {}
    for record in records:
        dept = str(record.get("department") or "Unfiled").strip() or "Unfiled"
        rtype = str(record.get("record_type") or "OTHER").strip().upper() or "OTHER"
        amount = float(record.get("amount") or 0.0)

        node = departments.setdefault(
            dept,
            {
                "id": folder_id(dept),
                "name": dept,
                "kind": "department",
                "count": 0,
                "amount": 0.0,
                "retention_years": 0,
                "children": {},
            },
        )
        node["count"] += 1
        node["amount"] += amount

        child = node["children"].setdefault(
            rtype,
            {
                "id": folder_id(dept, rtype),
                "name": rtype.replace("_", " ").title(),
                "kind": "type",
                "count": 0,
                "amount": 0.0,
                "retention_years": retention_years(rtype),
            },
        )
        child["count"] += 1
        child["amount"] += amount

    tree: List[Dict[str, Any]] = []
    for dept_name in sorted(departments):
        node = departments[dept_name]
        children = [node["children"][key] for key in sorted(node["children"])]
        node["children"] = children
        node["retention_years"] = max((c["retention_years"] for c in children), default=DEFAULT_RETENTION_YEARS)
        node["amount"] = round(node["amount"], 2)
        for child in children:
            child["amount"] = round(child["amount"], 2)
        tree.append(node)
    return tree


def records_in_folder(records: Iterable[Dict[str, Any]], target: str) -> List[Dict[str, Any]]:
    """Return the records filed under a folder id (department or leaf)."""
    if not target:
        return list(records)
    if target.startswith("dept:") and "/type:" in target:
        dept, rtype = target[len("dept:") :].split("/type:", 1)
        return [
            r
            for r in records
            if str(r.get("department") or "Unfiled") == dept
            and str(r.get("record_type") or "").upper() == rtype.upper()
        ]
    if target.startswith("dept:"):
        dept = target[len("dept:") :]
        return [r for r in records if str(r.get("department") or "Unfiled") == dept]
    return list(records)


def __getattr__(name: str):
    if name in ("STANDARD_SYSTEM_FOLDERS", "RECORD_TYPE_SCHEMAS", "RecordFolderService", "auto_file_record"):
        from core import records_workspace
        return getattr(records_workspace, name)
    raise AttributeError(name)
