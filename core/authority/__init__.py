"""
ZONATA Canonical Authority, Approvals, Delegations, and Principal Separation (OpenCode Step 2C)
"""

from typing import Optional, Any
import pathlib
from core.db import db, DatabaseDialect

from core.authority.types import (
    ActionClass,
    RESERVED_ACTION_CLASSES,
    PrincipalType,
    GOVERNED_PRINCIPAL_TYPES,
    AutonomyLevel,
    AUTONOMY_RANK,
    AuthorityError,
    Rule15Violation,
    DelegationError,
    DelegationAuthorityExceededError,
    DelegationRevokedError,
    SelfApprovalError,
    AIApprovalError,
    PayloadDigestMismatchError,
    PolicyStepOutcome,
    PolicyDecisionResult,
)
from core.authority.profiles import (
    GRADE_AUTHORITY,
    TIER_RANK,
    AuthorityProfileManager,
    authority_profile_manager,
)
from core.authority.delegation import (
    DelegationManager,
    delegation_manager,
)
from core.authority.approvals import (
    HIGH_STAKES_ACTION_CLASSES,
    compute_payload_digest,
    ApprovalsManager,
    approvals_manager,
)
from core.authority.budget_guard import (
    SpendBudgetGuard,
    spend_budget_guard,
)
from core.authority.constitution import (
    ConstitutionManager,
    constitution_manager,
)
from core.authority.autonomy import (
    compute_effective_autonomy,
)


def _apply_authority_migrations(conn: Any, root_dir: pathlib.Path) -> None:
    is_sqlite = getattr(db, "dialect", None) == DatabaseDialect.SQLITE
    dialect_dir = "common" if is_sqlite else "pg"
    if not db.pg_tables_ready(
        conn,
        "policy_decisions",
        "authority_profiles",
        "authority_delegations",
        "action_approvals",
        "company_constitutions",
    ):
        sql_path = root_dir / "migrations" / dialect_dir / "0020_action_gateway_and_authority.sql"
        if sql_path.exists():
            if is_sqlite and hasattr(conn, "executescript"):
                conn.executescript(sql_path.read_text(encoding="utf-8"))
            else:
                conn.execute(sql_path.read_text(encoding="utf-8"))
    if not db.pg_tables_ready(conn, "company_spend_budgets", "authority_spend_ledger"):
        m0036 = root_dir / "migrations" / dialect_dir / "0036_step10_spend_budgets_and_ledger.sql"
        if m0036.exists():
            if is_sqlite and hasattr(conn, "executescript"):
                conn.executescript(m0036.read_text(encoding="utf-8"))
            else:
                conn.execute(m0036.read_text(encoding="utf-8"))
    spend_budget_guard._ensure_table(conn)
    authority_profile_manager._ensure_spend_ledger(conn)


def ensure_authority_tables(conn: Optional[Any] = None) -> None:
    """Ensures policy_decisions, authority_profiles, spend budgets/ledger, and approvals exist."""
    root_dir = pathlib.Path(__file__).resolve().parent.parent.parent
    if conn is not None:
        _apply_authority_migrations(conn, root_dir)
        return
    with db.get_connection() as connection:
        _apply_authority_migrations(connection, root_dir)
        if getattr(db, "dialect", None) == DatabaseDialect.SQLITE:
            connection.commit()


# Ensure tables on initial import
try:
    ensure_authority_tables()
except Exception:
    pass
