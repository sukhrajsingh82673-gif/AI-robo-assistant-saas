#!/usr/bin/env python3
"""Apply the base schema and Step 10 additive migrations with the migrator role.

The API and worker run as least-privilege roles without CREATE on ``public``.
This one-shot Compose service runs before them so the integration cell starts
from a migrated database instead of relying on runtime DDL.
"""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.db import db


STEP10_MIGRATIONS = (
    "migrations/pg/0036_step10_spend_budgets_and_ledger.sql",
    "migrations/pg/0037_step10_agent_cert_company_scope.sql",
)


def main() -> int:
    db.verify_readiness()
    from migrations.pg_runner import apply_pending_migrations

    pg_res = apply_pending_migrations()
    print(
        f"pg_runner: status={pg_res.get('status')} "
        f"applied={pg_res.get('applied_count')}/{pg_res.get('total_count')} "
        f"newly_applied={len(pg_res.get('newly_applied') or [])} "
        f"pending={len(pg_res.get('pending') or [])}"
    )
    if pg_res.get("status") != "OK":
        print(f"pg_runner failed: {pg_res.get('error')}", file=sys.stderr)
        return 1
    db._init_db()
    with db.get_connection() as conn:
        for rel in STEP10_MIGRATIONS:
            path = REPO_ROOT / rel
            conn.execute(path.read_text(encoding="utf-8"))
        conn.commit()
    from tests.schema_bootstrap import init_all_subsystem_schemas

    init_all_subsystem_schemas()
    # API module-level singletons that still own idempotent DDL. Create the
    # table without seeding tenant data from the migration process.
    from core.enterprise_agent_factory import EnterpriseAgentFactory

    EnterpriseAgentFactory.__new__(EnterpriseAgentFactory)._init_db()
    from core.baseline.outbox import ensure_outbox_tables

    ensure_outbox_tables()
    # Remaining module-level DDL owners: create their tables once as the
    # migrator so the DML-only API/worker roles never need schema CREATE.
    from core.mcp.client import GovernedMCPClient

    GovernedMCPClient()
    from core.kaizen.metrics import KaizenMetricsStore

    KaizenMetricsStore()

    print("integration schema migrated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
