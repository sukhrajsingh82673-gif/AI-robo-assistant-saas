"""ZONATA Action Autonomy Ladder (L0-L3), Owner Permission Policies & Shadow Mode (Step 2).

Owner permission defaults:
- READ_INTERNAL, CREATE_DOCUMENT (draft): ALONE (L2_ACT_AND_REPORT / allowed without asking).
- SEND_EXTERNAL_MESSAGE, EXTERNAL_API_WRITE (send / publish): ASK_OWNER (L1_ASK) by default.
  Owner may allow a routine type to run alone WITH a positive daily limit, and switch it off anytime.
- COMMIT_SPEND, POST_LEDGER, FINANCIAL_TRANSFER, DELETE_DATA, CHANGE_PERMISSION,
  LEGAL_COMMITMENT: ALWAYS ASK_OWNER (locked; even the owner cannot turn these autonomous).

Invariants:
- Only the human OWNER may raise an action type's autonomy level or daily limit.
- Any failure automatically lowers the autonomy level by one step (floor L0).
- Daily quota consumption is atomic (CAS under lock / PG row lock).
- Shadow mode executes zero side effects and records comparison against expected.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, List, Optional, Tuple

from core.authority.types import PrincipalType, Rule15Violation
from core.db import db

_PERM_LOCK = threading.RLock()
_PERM_SCHEMA_READY: set = set()


class ActionAutonomyTier(IntEnum):
    L0_DRAFT = 0
    L1_ASK = 1
    L2_ACT_AND_REPORT = 2
    L3_AUTONOMOUS = 3


# Locked: money, delete, legal commitment, and access changes MUST always ask the owner.
ALWAYS_ASK_CLASSES = frozenset({
    "COMMIT_SPEND",
    "POST_LEDGER",
    "FINANCIAL_TRANSFER",
    "PAY",
    "DELETE_DATA",
    "LEGAL_COMMITMENT",
    "CHANGE_PERMISSION",
})

# Safe defaults: read/draft alone; send/publish/pay/delete/access ask.
DEFAULT_ALONE_CLASSES = frozenset({
    "READ_INTERNAL",
    "CREATE_DOCUMENT",
    "DRAFT",
})

MANAGED_ACTION_CLASSES = (
    "READ_INTERNAL",
    "CREATE_DOCUMENT",
    "DRAFT",
    "SEND_EXTERNAL_MESSAGE",
    "EXTERNAL_API_WRITE",
    "COMMIT_SPEND",
    "POST_LEDGER",
    "FINANCIAL_TRANSFER",
    "DELETE_DATA",
    "CHANGE_PERMISSION",
    "LEGAL_COMMITMENT",
)


@dataclass
class ShadowRunRecord:
    tenant_id: str
    capability: str
    proposed_output: Dict[str, Any]
    expected_output: Dict[str, Any]
    matched: bool
    side_effects_executed: int
    recorded_at: float = field(default_factory=time.time)


class ActionAutonomyRegistry:
    """Tracks per-(tenant, action_type) autonomy tiers, persisted owner permissions, daily limits, and shadow runs."""

    def __init__(self) -> None:
        self._tiers: Dict[Tuple[str, str], ActionAutonomyTier] = {}
        self._shadow_runs: List[ShadowRunRecord] = []

    def _ensure_tables(self) -> None:
        if db.is_postgresql():
            return
        db_key = getattr(db, "db_path", None) or "default"
        if db_key in _PERM_SCHEMA_READY:
            return
        with _PERM_LOCK:
            if db_key in _PERM_SCHEMA_READY:
                return
            with db.get_connection() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS action_permission_policies (
                        tenant_id TEXT NOT NULL,
                        company_id TEXT NOT NULL,
                        action_class TEXT NOT NULL,
                        tier INTEGER NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        daily_limit INTEGER,
                        updated_by TEXT NOT NULL DEFAULT '',
                        updated_at DOUBLE PRECISION NOT NULL,
                        PRIMARY KEY (tenant_id, company_id, action_class)
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS action_permission_usage (
                        tenant_id TEXT NOT NULL,
                        company_id TEXT NOT NULL,
                        action_class TEXT NOT NULL,
                        utc_day TEXT NOT NULL,
                        used_count INTEGER NOT NULL DEFAULT 0,
                        updated_at DOUBLE PRECISION NOT NULL,
                        PRIMARY KEY (tenant_id, company_id, action_class, utc_day)
                    )
                """)
                conn.commit()
            _PERM_SCHEMA_READY.add(db_key)

    @staticmethod
    def _utc_day(now: Optional[float] = None) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(now or time.time()))

    def get_tier(self, tenant_id: str, action_type: str) -> ActionAutonomyTier:
        key = action_type.upper()
        if key in ALWAYS_ASK_CLASSES:
            return ActionAutonomyTier.L1_ASK
        return self._tiers.get((tenant_id, action_type), ActionAutonomyTier.L0_DRAFT)

    def set_tier(
        self,
        tenant_id: str,
        action_type: str,
        new_tier: ActionAutonomyTier,
        *,
        actor_type: str,
    ) -> ActionAutonomyTier:
        key = action_type.upper()
        if key in ALWAYS_ASK_CLASSES and new_tier >= ActionAutonomyTier.L2_ACT_AND_REPORT:
            raise ValueError(
                f"Action class '{key}' (money, delete, legal, or access change) must always ask the owner."
            )
        current = self.get_tier(tenant_id, action_type)
        if new_tier > current and actor_type != PrincipalType.OWNER.value:
            raise Rule15Violation(
                f"Only OWNER may raise autonomy tier for '{action_type}' ({current.name} -> {new_tier.name}); got '{actor_type}'."
            )
        self._tiers[(tenant_id, action_type)] = new_tier
        return new_tier

    def is_action_off(self, tenant_id: str, company_id: str, action_class: str) -> bool:
        """Return True when the Owner explicitly switched this action type OFF.

        Applies to EVERY action class including READ_INTERNAL, CREATE_DOCUMENT, DRAFT,
        and high-stakes classes (even if an approval or grant exists).
        """
        cls_up = str(action_class or "READ_INTERNAL").upper()
        self._ensure_tables()
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT tier, enabled FROM action_permission_policies
                    WHERE tenant_id = ? AND company_id = ? AND action_class = ?
                    """,
                    (tenant_id, company_id, cls_up),
                ).fetchone()
            if not row:
                return False
            return int(row[0]) == int(ActionAutonomyTier.L0_DRAFT) and not bool(row[1])
        except Exception as exc:
            if "no such table" in str(exc).lower() or "does not exist" in str(exc).lower():
                return False
            # Fail closed on unexpected DB errors
            return True

    def get_policy(
        self,
        tenant_id: str,
        company_id: str,
        action_class: str,
    ) -> Dict[str, Any]:
        """Return effective permission policy for (tenant, company, action_class)."""
        cls_up = str(action_class or "READ_INTERNAL").upper()
        locked = cls_up in ALWAYS_ASK_CLASSES
        default_tier = (
            ActionAutonomyTier.L2_ACT_AND_REPORT
            if (cls_up in DEFAULT_ALONE_CLASSES and not locked)
            else ActionAutonomyTier.L1_ASK
        )
        tier = default_tier
        enabled = cls_up in DEFAULT_ALONE_CLASSES
        daily_limit: Optional[int] = None
        updated_by = "default"
        updated_at = 0.0
        has_row = False

        self._ensure_tables()
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT tier, enabled, daily_limit, updated_by, updated_at
                    FROM action_permission_policies
                    WHERE tenant_id = ? AND company_id = ? AND action_class = ?
                    """,
                    (tenant_id, company_id, cls_up),
                ).fetchone()
            if row:
                has_row = True
                tier = ActionAutonomyTier(int(row[0]))
                enabled = bool(row[1])
                daily_limit = int(row[2]) if row[2] is not None else None
                updated_by = str(row[3] or "")
                updated_at = float(row[4] or 0.0)
        except Exception:
            pass

        is_off = has_row and (not enabled) and tier == ActionAutonomyTier.L0_DRAFT
        if locked and not is_off:
            enabled = False
            tier = ActionAutonomyTier.L1_ASK

        used_today = self.get_daily_usage(tenant_id, company_id, cls_up)
        can_run_alone = (
            not is_off
            and not locked
            and (
                cls_up in DEFAULT_ALONE_CLASSES
                or (enabled and tier >= ActionAutonomyTier.L2_ACT_AND_REPORT and (daily_limit is not None and daily_limit >= 1))
            )
        )
        if is_off:
            mode = "OFF"
        elif cls_up in DEFAULT_ALONE_CLASSES and not locked:
            mode = "ALONE"
        elif locked:
            mode = "ASK_OWNER"
        elif can_run_alone:
            mode = "ALONE"
        else:
            mode = "ASK_OWNER"

        return {
            "tenant_id": tenant_id,
            "company_id": company_id,
            "action_class": cls_up,
            "mode": mode,
            "tier": tier.name,
            "tier_value": int(tier),
            "enabled": bool(enabled),
            "daily_limit": daily_limit,
            "used_today": used_today,
            "locked_always_ask": locked,
            "can_run_alone": can_run_alone,
            "updated_by": updated_by,
            "updated_at": updated_at,
        }

    def _format_policy(
        self,
        tenant_id: str,
        company_id: str,
        cls_up: str,
        row: Optional[Tuple[Any, ...]],
        used_today: int,
    ) -> Dict[str, Any]:
        locked = cls_up in ALWAYS_ASK_CLASSES
        default_tier = (
            ActionAutonomyTier.L2_ACT_AND_REPORT
            if (cls_up in DEFAULT_ALONE_CLASSES and not locked)
            else ActionAutonomyTier.L1_ASK
        )
        tier = default_tier
        enabled = cls_up in DEFAULT_ALONE_CLASSES
        daily_limit: Optional[int] = None
        updated_by = "default"
        updated_at = 0.0
        has_row = row is not None
        if row is not None:
            tier = ActionAutonomyTier(int(row[0]))
            enabled = bool(row[1])
            daily_limit = int(row[2]) if row[2] is not None else None
            updated_by = str(row[3] or "")
            updated_at = float(row[4] or 0.0)

        is_off = has_row and (not enabled) and tier == ActionAutonomyTier.L0_DRAFT
        if locked and not is_off:
            enabled = False
            tier = ActionAutonomyTier.L1_ASK

        can_run_alone = (
            not is_off
            and not locked
            and (
                cls_up in DEFAULT_ALONE_CLASSES
                or (enabled and tier >= ActionAutonomyTier.L2_ACT_AND_REPORT and (daily_limit is not None and daily_limit >= 1))
            )
        )
        if is_off:
            mode = "OFF"
        elif cls_up in DEFAULT_ALONE_CLASSES and not locked:
            mode = "ALONE"
        elif locked:
            mode = "ASK_OWNER"
        elif can_run_alone:
            mode = "ALONE"
        else:
            mode = "ASK_OWNER"

        return {
            "tenant_id": tenant_id,
            "company_id": company_id,
            "action_class": cls_up,
            "mode": mode,
            "tier": tier.name,
            "tier_value": int(tier),
            "enabled": bool(enabled),
            "daily_limit": daily_limit,
            "used_today": int(used_today),
            "locked_always_ask": locked,
            "can_run_alone": can_run_alone,
            "updated_by": updated_by,
            "updated_at": updated_at,
        }

    def list_policies(self, tenant_id: str, company_id: str) -> List[Dict[str, Any]]:
        """Fetch all managed policies and today's usage in a single DB connection (2 queries)."""
        self._ensure_tables()
        pol_map: Dict[str, Tuple[Any, ...]] = {}
        usage_map: Dict[str, int] = {}
        day = self._utc_day()
        try:
            with db.get_connection() as conn:
                for r in conn.execute(
                    """
                    SELECT action_class, tier, enabled, daily_limit, updated_by, updated_at
                    FROM action_permission_policies
                    WHERE tenant_id = ? AND company_id = ?
                    """,
                    (tenant_id, company_id),
                ).fetchall():
                    pol_map[str(r[0]).upper()] = (r[1], r[2], r[3], r[4], r[5])
                for u in conn.execute(
                    """
                    SELECT action_class, used_count
                    FROM action_permission_usage
                    WHERE tenant_id = ? AND company_id = ? AND utc_day = ?
                    """,
                    (tenant_id, company_id, day),
                ).fetchall():
                    usage_map[str(u[0]).upper()] = int(u[1] or 0)
        except Exception:
            pass
        return [
            self._format_policy(tenant_id, company_id, cls, pol_map.get(cls), usage_map.get(cls, 0))
            for cls in MANAGED_ACTION_CLASSES
        ]

    def set_policy(
        self,
        *,
        tenant_id: str,
        company_id: str,
        action_class: str,
        mode: str,
        daily_limit: Optional[int],
        enabled: bool = True,
        actor_id: str,
        actor_type: str,
    ) -> Dict[str, Any]:
        """Set owner permission policy for an action class. Rejects non-OWNER and locked classes."""
        if actor_type != PrincipalType.OWNER.value:
            raise Rule15Violation(f"Only the workspace OWNER may change action permissions; got '{actor_type}'.")
        cls_up = str(action_class or "").strip().upper()
        if not cls_up:
            raise ValueError("action_class is required")
        mode_up = str(mode or "ASK_OWNER").strip().upper()
        if mode_up not in ("ALONE", "ASK_OWNER", "OFF"):
            raise ValueError("mode must be 'ALONE', 'ASK_OWNER', or 'OFF'")

        if cls_up in ALWAYS_ASK_CLASSES and mode_up == "ALONE":
            raise ValueError(
                f"Action class '{cls_up}' (money, delete, legal commitment, or access change) must always ask the owner."
            )

        if mode_up == "ALONE" and cls_up not in DEFAULT_ALONE_CLASSES:
            if not enabled:
                mode_up = "OFF"
            else:
                if daily_limit is None or int(daily_limit) < 1:
                    raise ValueError("Allowing a routine action type to run alone requires a daily_limit >= 1.")
                daily_limit = int(daily_limit)
                tier = ActionAutonomyTier.L2_ACT_AND_REPORT
        elif mode_up == "ALONE":
            tier = ActionAutonomyTier.L2_ACT_AND_REPORT
            enabled = True
        elif mode_up == "OFF":
            tier = ActionAutonomyTier.L0_DRAFT
            enabled = False
        else:
            tier = ActionAutonomyTier.L1_ASK
            enabled = False

        now = time.time()
        self._ensure_tables()
        with _PERM_LOCK, db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO action_permission_policies (
                    tenant_id, company_id, action_class, tier, enabled, daily_limit, updated_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (tenant_id, company_id, action_class) DO UPDATE SET
                    tier = EXCLUDED.tier,
                    enabled = EXCLUDED.enabled,
                    daily_limit = EXCLUDED.daily_limit,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = EXCLUDED.updated_at
                """,
                (tenant_id, company_id, cls_up, int(tier), int(bool(enabled)), daily_limit, actor_id, now),
            )
            conn.commit()
        return self.get_policy(tenant_id, company_id, cls_up)

    def get_daily_usage(self, tenant_id: str, company_id: str, action_class: str, utc_day: Optional[str] = None) -> int:
        day = utc_day or self._utc_day()
        self._ensure_tables()
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT used_count FROM action_permission_usage
                    WHERE tenant_id = ? AND company_id = ? AND action_class = ? AND utc_day = ?
                    """,
                    (tenant_id, company_id, action_class.upper(), day),
                ).fetchone()
            return int(row[0]) if row else 0
        except Exception:
            return 0

    def try_consume_daily_allowance(
        self,
        tenant_id: str,
        company_id: str,
        action_class: str,
        *,
        now: Optional[float] = None,
    ) -> Tuple[bool, str]:
        """Check whether a governed action may run alone under Owner policy and atomically consume 1 daily slot.

        Returns ``(True, 'ROUTINE_ALLOWED')`` or ``(False, reason_code)``.
        ALWAYS returns ``(False, 'ALWAYS_ASK_CLASS')`` for money, delete, legal, and permission changes.
        """
        cls_up = str(action_class or "").upper()
        if self.is_action_off(tenant_id, company_id, cls_up):
            return False, "ACTION_TYPE_OFF"
        if cls_up in ALWAYS_ASK_CLASSES:
            return False, "ALWAYS_ASK_CLASS"
        if cls_up in DEFAULT_ALONE_CLASSES:
            return True, "DEFAULT_ALONE"

        with _PERM_LOCK:
            pol = self.get_policy(tenant_id, company_id, cls_up)
            if not pol["enabled"] or not pol["can_run_alone"]:
                return False, "ASK_OWNER_REQUIRED"
            limit = pol.get("daily_limit")
            if limit is None or int(limit) < 1:
                return False, "DAILY_LIMIT_REQUIRED"

            day = self._utc_day(now)
            ts = time.time() if now is None else now
            self._ensure_tables()
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO action_permission_usage (
                        tenant_id, company_id, action_class, utc_day, used_count, updated_at
                    ) VALUES (?, ?, ?, ?, 0, ?)
                    ON CONFLICT (tenant_id, company_id, action_class, utc_day) DO NOTHING
                    """,
                    (tenant_id, company_id, cls_up, day, ts),
                )
                cur = conn.execute(
                    """
                    UPDATE action_permission_usage
                    SET used_count = used_count + 1, updated_at = ?
                    WHERE tenant_id = ? AND company_id = ? AND action_class = ? AND utc_day = ?
                      AND used_count < ?
                    """,
                    (ts, tenant_id, company_id, cls_up, day, int(limit)),
                )
                conn.commit()
                if (cur.rowcount or 0) != 1:
                    return False, "DAILY_LIMIT_REACHED"
            return True, "ROUTINE_ALLOWED"

    def record_failure(self, tenant_id: str, action_type: str) -> ActionAutonomyTier:
        current = self.get_tier(tenant_id, action_type)
        lowered = ActionAutonomyTier(max(0, int(current) - 1))
        self._tiers[(tenant_id, action_type)] = lowered
        return lowered

    def record_shadow_comparison(
        self,
        *,
        tenant_id: str,
        capability: str,
        proposed_output: Dict[str, Any],
        expected_output: Dict[str, Any],
    ) -> ShadowRunRecord:
        rec = ShadowRunRecord(
            tenant_id=tenant_id,
            capability=capability,
            proposed_output=dict(proposed_output),
            expected_output=dict(expected_output),
            matched=(proposed_output == expected_output),
            side_effects_executed=0,
        )
        self._shadow_runs.append(rec)
        return rec

    def shadow_runs(self, tenant_id: str, capability: str) -> List[ShadowRunRecord]:
        return [r for r in self._shadow_runs if r.tenant_id == tenant_id and r.capability == capability]


action_autonomy_registry = ActionAutonomyRegistry()
