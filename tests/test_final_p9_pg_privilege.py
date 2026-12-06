"""Final Phase 9 — least-privilege PostgreSQL bootstrap.

The production API/worker roles are DML-only. Schema is created once by the
migrator service, and runtime ``_ensure_tables`` calls must skip DDL when the
tables already exist instead of failing with "permission denied for schema".
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

GUARDED = (
    "core/mcp/client.py",
    "core/cryptographic_approvals.py",
    "core/economic_governance.py",
    "core/kaizen/metrics.py",
)


def test_prod_compose_runs_migrator_before_api_and_worker():
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "zonata-migrate:" in compose
    assert compose.count("condition: service_completed_successfully") >= 2
    assert "scripts/integration_migrate.py" in compose
    assert "zonata_migrator" in compose


def test_migration_covers_runtime_ddl_owners():
    migrate = (ROOT / "scripts/integration_migrate.py").read_text(encoding="utf-8")
    assert "GovernedMCPClient" in migrate
    assert "KaizenMetricsStore" in migrate


def test_runtime_ddl_owners_skip_when_tables_ready():
    for rel in GUARDED:
        source = (ROOT / rel).read_text(encoding="utf-8")
        assert "pg_tables_ready" in source, f"{rel} still attempts runtime DDL"
