"""Regression checks for split requirement locks and PostgreSQL SQL-comment safety."""

from __future__ import annotations

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

SPLIT_LOCK_FILES = (
    "requirements/core-pydantic2.txt",
    "requirements/agents.txt",
    "requirements/durable.txt",
    "requirements/connectors.txt",
)


def test_split_requirement_files_have_no_conflicting_pins():
    seen: dict[str, list[tuple[str, str]]] = {}
    for rel in SPLIT_LOCK_FILES:
        path = REPO_ROOT / rel
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", line.strip())
            if m:
                pkg = m.group(1).lower().replace("-", "_")
                seen.setdefault(pkg, []).append((rel, m.group(2)))
    conflicts = {
        pkg: vals for pkg, vals in seen.items() if len({v for _, v in vals}) > 1
    }
    assert conflicts == {}, f"Conflicting pins across split lockfiles: {conflicts}"


def test_core_db_sql_comments_contain_no_semicolons():
    """Naive ';' SQL splitters break when a '--' comment contains a semicolon (e.g. assistant_jobs)."""
    text = (REPO_ROOT / "core" / "db.py").read_text(encoding="utf-8")
    offenders = [
        f"core/db.py:{idx}: {line.strip()}"
        for idx, line in enumerate(text.splitlines(), 1)
        if line.lstrip().startswith("--") and ";" in line
    ]
    assert offenders == [], f"Semicolon inside SQL comment breaks PG splitting: {offenders}"
