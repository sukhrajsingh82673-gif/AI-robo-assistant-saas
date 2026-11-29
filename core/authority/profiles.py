"""
Authority Profiles (G1 to G9) and Rule 15 Principal Separation (OpenCode Step 2C)
"""

import json
import logging
import time
from typing import Dict, Any, Optional

from core.db import db, tenant_scoped_class
from core.authority.types import ActionClass, PrincipalType, Rule15Violation, GOVERNED_PRINCIPAL_TYPES
from core.workforce_architecture import GRADE_AUTHORITY, TIER_RANK

logger = logging.getLogger("zonata.authority.profiles")


@tenant_scoped_class
class AuthorityProfileManager:
    """Manages and enforces corporate authority profiles across G1 to G9 tiers."""

    def __init__(self):
        pass

    def get_profile(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: Optional[str] = None,
        grade: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolves authority profile from authority_profiles table, or falls back to standard GRADE_AUTHORITY."""
        # 1. Check database for customized profile
        if principal_id:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT profile_id, grade, tier, single_spend_limit_usd, monthly_spend_limit_usd,
                           can_hire, can_delegate, can_modify_sops, allowed_action_classes
                    FROM authority_profiles
                    WHERE tenant_id = ? AND company_id = ? AND principal_id = ?
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (tenant_id, company_id, principal_id),
                )
                row = cur.fetchone()
                if row:
                    allowed_actions = json.loads(row[8]) if row[8] else None
                    return {
                        "profile_id": row[0],
                        "grade": row[1],
                        "tier": row[2],
                        "single": row[3],
                        "monthly": row[4],
                        "can_hire": bool(row[5]),
                        "can_delegate": bool(row[6]),
                        "can_modify_sops": bool(row[7]),
                        "allowed_action_classes": allowed_actions,
                    }

        # 2. Fall back to standard G1-G9 catalog from code
        effective_grade = grade or "G9"
        std = GRADE_AUTHORITY.get(effective_grade, GRADE_AUTHORITY["G9"])
        return {
            "profile_id": f"std_{effective_grade.lower()}",
            "grade": effective_grade,
            "tier": std["tier"],
            "single": std["single"],
            "monthly": std["monthly"],
            "can_hire": std["can_hire"],
            "can_delegate": std["can_delegate"],
            "can_modify_sops": std["can_modify_sops"],
            "allowed_action_classes": None,
        }

    def set_profile(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        grade: str,
        single_spend_limit_usd: Optional[int] = None,
        monthly_spend_limit_usd: Optional[int] = None,
        can_hire: Optional[bool] = None,
        can_delegate: Optional[bool] = None,
        can_modify_sops: Optional[bool] = None,
        caller_principal_type: str = PrincipalType.HUMAN.value,
    ) -> Dict[str, Any]:
        """Sets or updates an authority profile. Enforces Rule 15 principal separation."""
        if caller_principal_type in [p.value for p in GOVERNED_PRINCIPAL_TYPES]:
            msg = f"Rule 15 Violation: Principal type '{caller_principal_type}' is prohibited from writing authority profiles."
            logger.error(msg)
            raise Rule15Violation(msg)

        std = GRADE_AUTHORITY.get(grade, GRADE_AUTHORITY["G9"])
        single = single_spend_limit_usd if single_spend_limit_usd is not None else std["single"]
        monthly = monthly_spend_limit_usd if monthly_spend_limit_usd is not None else std["monthly"]
        hire = can_hire if can_hire is not None else std["can_hire"]
        delegate = can_delegate if can_delegate is not None else std["can_delegate"]
        modify_sops = can_modify_sops if can_modify_sops is not None else std["can_modify_sops"]

        now = time.time()
        profile_id = f"prof_{tenant_id}_{company_id}_{principal_id}"

        with db.get_connection() as conn:
            cur = conn.cursor()
            if db.is_postgresql():
                cur.execute(
                    """
                    INSERT INTO authority_profiles (
                        profile_id, tenant_id, company_id, principal_id, grade, tier,
                        single_spend_limit_usd, monthly_spend_limit_usd, can_hire, can_delegate,
                        can_modify_sops, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (profile_id) DO UPDATE SET
                        grade = EXCLUDED.grade,
                        tier = EXCLUDED.tier,
                        single_spend_limit_usd = EXCLUDED.single_spend_limit_usd,
                        monthly_spend_limit_usd = EXCLUDED.monthly_spend_limit_usd,
                        can_hire = EXCLUDED.can_hire,
                        can_delegate = EXCLUDED.can_delegate,
                        can_modify_sops = EXCLUDED.can_modify_sops,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        profile_id, tenant_id, company_id, principal_id, grade, std["tier"],
                        single, monthly, int(hire), int(delegate), int(modify_sops), now, now
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO authority_profiles (
                        profile_id, tenant_id, company_id, principal_id, grade, tier,
                        single_spend_limit_usd, monthly_spend_limit_usd, can_hire, can_delegate,
                        can_modify_sops, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (profile_id) DO UPDATE SET
                        grade = EXCLUDED.grade,
                        tier = EXCLUDED.tier,
                        single_spend_limit_usd = EXCLUDED.single_spend_limit_usd,
                        monthly_spend_limit_usd = EXCLUDED.monthly_spend_limit_usd,
                        can_hire = EXCLUDED.can_hire,
                        can_delegate = EXCLUDED.can_delegate,
                        can_modify_sops = EXCLUDED.can_modify_sops,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        profile_id, tenant_id, company_id, principal_id, grade, std["tier"],
                        single, monthly, int(hire), int(delegate), int(modify_sops), now, now
                    ),
                )
            conn.commit()

        return {
            "profile_id": profile_id,
            "tenant_id": tenant_id,
            "company_id": company_id,
            "principal_id": principal_id,
            "grade": grade,
            "tier": std["tier"],
            "single": single,
            "monthly": monthly,
            "can_hire": hire,
            "can_delegate": delegate,
            "can_modify_sops": modify_sops,
        }

    @staticmethod
    def _period_start(now: Optional[float] = None) -> str:
        return time.strftime("%Y-%m", time.gmtime(now or time.time()))

    def _ensure_spend_ledger(self, conn) -> None:
        if db.is_postgresql():
            return
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS authority_spend_ledger (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                period_start TEXT NOT NULL,
                spent_minor_units INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL,
                UNIQUE(tenant_id, company_id, principal_id, period_start)
            )
            """
        )

    def get_monthly_spent(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        period_start: Optional[str] = None,
    ) -> int:
        period = period_start or self._period_start()
        with db.get_connection() as conn:
            self._ensure_spend_ledger(conn)
            row = conn.execute(
                """
                SELECT spent_minor_units FROM authority_spend_ledger
                WHERE tenant_id = ? AND company_id = ? AND principal_id = ? AND period_start = ?
                """,
                (tenant_id, company_id, principal_id, period),
            ).fetchone()
        return int(row[0]) if row else 0

    def record_spend(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        amount_minor_units: int,
        period_start: Optional[str] = None,
    ) -> int:
        if amount_minor_units <= 0:
            return self.get_monthly_spent(tenant_id, company_id, principal_id, period_start)
        period = period_start or self._period_start()
        now = time.time()
        ledger_id = f"asl_{tenant_id}_{company_id}_{principal_id}_{period}"
        with db.get_connection() as conn:
            self._ensure_spend_ledger(conn)
            if db.is_postgresql():
                conn.execute(
                    """
                    INSERT INTO authority_spend_ledger (
                        id, tenant_id, company_id, principal_id, period_start,
                        spent_minor_units, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (tenant_id, company_id, principal_id, period_start)
                    DO UPDATE SET spent_minor_units = authority_spend_ledger.spent_minor_units
                        + EXCLUDED.spent_minor_units,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (ledger_id, tenant_id, company_id, principal_id, period, amount_minor_units, now),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO authority_spend_ledger (
                        id, tenant_id, company_id, principal_id, period_start,
                        spent_minor_units, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (tenant_id, company_id, principal_id, period_start)
                    DO UPDATE SET spent_minor_units = spent_minor_units + excluded.spent_minor_units,
                        updated_at = excluded.updated_at
                    """,
                    (ledger_id, tenant_id, company_id, principal_id, period, amount_minor_units, now),
                )
            conn.commit()
        return self.get_monthly_spent(tenant_id, company_id, principal_id, period)

    def check_monthly_limit(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        amount_minor_units: int,
        monthly_limit_usd: Optional[int],
    ) -> bool:
        if monthly_limit_usd is None:
            return True
        limit_minor = int(monthly_limit_usd) * 100
        if limit_minor <= 0:
            return amount_minor_units <= 0
        spent = self.get_monthly_spent(tenant_id, company_id, principal_id)
        return (spent + amount_minor_units) <= limit_minor


authority_profile_manager = AuthorityProfileManager()
