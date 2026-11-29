"""Regression: the base schema must create the enterprise kill-switch table.

ActionGateway queries ``enterprise_killswitch_matrix`` before any component
instantiates ``KillSwitchMatrix``. A fresh database that only runs the base
schema must therefore contain that table, otherwise every ledger posting is
rejected with ``KILL_SWITCH_UNAVAILABLE``.
"""

import sqlite3

from core.db import SCHEMA_SQL


def test_base_schema_creates_enterprise_killswitch_matrix():
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SCHEMA_SQL)
        row = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'enterprise_killswitch_matrix'"
        ).fetchone()
        assert row is not None
        columns = {
            r[1]
            for r in conn.execute(
                "PRAGMA table_info(enterprise_killswitch_matrix)"
            ).fetchall()
        }
        assert {
            "switch_id",
            "level",
            "target_id",
            "reason",
            "activated_by",
            "activated_at",
            "is_active",
            "deactivated_at",
            "deactivated_by",
        }.issubset(columns)
    finally:
        conn.close()
