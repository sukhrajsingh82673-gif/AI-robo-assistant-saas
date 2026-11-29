"""ZONATA Sovereign Core — Agent Runtime and Governance (OpenCode Step 2E)."""

from typing import Optional, Any
import pathlib
from core.db import db, DatabaseDialect

from core.agents.runtime import (
    ZonataAgentRuntime,
    AgentRunStatus,
)
from core.agents.certification import (
    AgentCertificationStatus,
    AgentCertificationService,
    certification_service,
)


def _apply_agent_migrations(conn: Any, root_dir: pathlib.Path) -> None:
    is_sqlite = getattr(db, "dialect", None) == DatabaseDialect.SQLITE
    dialect_dir = "common" if is_sqlite else "pg"
    if is_sqlite:
        try:
            cur = conn.execute("PRAGMA table_info(agent_certifications)")
            cols = [r[1] for r in cur.fetchall()]
            if cols and "company_id" not in cols:
                conn.execute("ALTER TABLE agent_certifications ADD COLUMN company_id TEXT")
                conn.commit()
        except Exception:
            pass
    for mig_name, tables in (
        ("0022_agent_runtime_and_tools.sql", ("agent_runs", "agent_run_steps", "agent_certifications")),
        ("0037_step10_agent_cert_company_scope.sql", ("agent_company_certifications",)),
    ):
        ready = db.pg_tables_ready(conn, *tables) if not is_sqlite and hasattr(db, "pg_tables_ready") else False
        if not ready:
            sql_path = root_dir / "migrations" / dialect_dir / mig_name
            if sql_path.exists():
                if is_sqlite and hasattr(conn, "executescript"):
                    conn.executescript(sql_path.read_text(encoding="utf-8"))
                else:
                    conn.execute(sql_path.read_text(encoding="utf-8"))


def ensure_agent_runtime_tables(conn: Optional[Any] = None) -> None:
    """Ensures agent_runs, agent_run_steps, agent_certifications, and agent_company_certifications exist."""
    root_dir = pathlib.Path(__file__).resolve().parent.parent.parent
    if conn is not None:
        _apply_agent_migrations(conn, root_dir)
        return
    with db.get_connection() as connection:
        _apply_agent_migrations(connection, root_dir)
        if getattr(db, "dialect", None) == DatabaseDialect.SQLITE:
            connection.commit()


# Ensure tables on import
try:
    ensure_agent_runtime_tables()
except Exception:
    pass

__all__ = [
    "ZonataAgentRuntime",
    "AgentRunStatus",
    "AgentCertificationStatus",
    "AgentCertificationService",
    "certification_service",
    "ensure_agent_runtime_tables",
]
