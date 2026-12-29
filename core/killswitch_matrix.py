"""
ZONATA UNIVERSAL AI COMPANY OPERATING SYSTEM — V10
Nine-Level Enterprise KillSwitch Matrix
Deterministic execution barrier evaluated at kernel boundary across:
GLOBAL, TENANT, COMPANY, SESSION, EXECUTION, DOMAIN, AGENT, EMPLOYEE, TOOL.
"""

import hashlib
import time
import logging
from typing import Dict, List, Optional, Any, Set
from .db import db

logger = logging.getLogger("zonata.killswitch")

class KillSwitchEngagedException(Exception):
    """Raised when an operation is halted by an active KillSwitch barrier."""
    pass

class KillSwitchLevel:
    GLOBAL = "GLOBAL"
    PLATFORM = "PLATFORM"
    TENANT = "TENANT"
    COMPANY = "COMPANY"
    SESSION = "SESSION"
    EXECUTION = "EXECUTION"
    MISSION = "MISSION"
    DOMAIN = "DOMAIN"
    AGENT = "AGENT"
    EMPLOYEE = "EMPLOYEE"
    TOOL = "TOOL"
    INTEGRATION = "INTEGRATION"
    MODEL_PROVIDER = "MODEL_PROVIDER"
    BROWSER_TERMINAL = "BROWSER_TERMINAL"
    FINANCE = "FINANCE"
    EXTERNAL_COMMUNICATION = "EXTERNAL_COMMUNICATION"

class KillSwitchMatrix:
    """
    Evaluates and enforces multi-tiered KillSwitch activations.
    """

    def __init__(self, tenant_id: str = "*"):
        self.tenant_id = tenant_id or "*"
        try:
            self._ensure_table()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning(
                "KillSwitchMatrix startup schema skipped: %s: %s",
                type(exc).__name__, exc,
            )

    def _ensure_table(self):
        with db.get_connection() as conn:
            if db.pg_tables_ready(conn, "enterprise_killswitch_matrix"):
                return
            conn.execute("""
            CREATE TABLE IF NOT EXISTS enterprise_killswitch_matrix (
                switch_id TEXT PRIMARY KEY,
                level TEXT NOT NULL,
                target_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL DEFAULT '*',
                company_id TEXT NOT NULL DEFAULT '*',
                reason TEXT NOT NULL,
                activated_by TEXT NOT NULL,
                activated_at REAL NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                deactivated_at REAL,
                deactivated_by TEXT
            );
            """)
            # Additive migration for pre-existing tables lacking tenant_id/company_id.
            if db.is_postgresql():
                if not db.pg_column_exists(conn, "enterprise_killswitch_matrix", "tenant_id"):
                    conn.execute(
                        "ALTER TABLE enterprise_killswitch_matrix "
                        "ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT '*'"
                    )
                if not db.pg_column_exists(conn, "enterprise_killswitch_matrix", "company_id"):
                    conn.execute(
                        "ALTER TABLE enterprise_killswitch_matrix "
                        "ADD COLUMN IF NOT EXISTS company_id TEXT NOT NULL DEFAULT '*'"
                    )
            else:
                try:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(enterprise_killswitch_matrix)").fetchall()}
                    if "tenant_id" not in cols:
                        conn.execute("ALTER TABLE enterprise_killswitch_matrix ADD COLUMN tenant_id TEXT NOT NULL DEFAULT '*'")
                    if "company_id" not in cols:
                        conn.execute("ALTER TABLE enterprise_killswitch_matrix ADD COLUMN company_id TEXT NOT NULL DEFAULT '*'")
                except Exception:
                    pass
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ks_level ON enterprise_killswitch_matrix(level, target_id, is_active);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ks_tenant_active ON enterprise_killswitch_matrix(tenant_id, is_active);")
            conn.commit()

    def _make_switch_id(self, level: str, scope_tenant_id: str, target_id: str) -> str:
        digest = hashlib.sha256(f"{level.upper()}:{scope_tenant_id}:{target_id}".encode("utf-8")).hexdigest()[:16]
        return f"ks_{level.lower()}_{digest}"

    def _resolve_scope_tenant(self, level: str, tenant_id: Optional[str] = None) -> str:
        if level.upper() in (KillSwitchLevel.GLOBAL, KillSwitchLevel.PLATFORM):
            return "*"
        return str(tenant_id if tenant_id is not None else self.tenant_id or "*")

    def activate(
        self,
        level: str,
        target_id: str,
        reason: str,
        activated_by: str = "HUMAN_OWNER",
        tenant_id: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> str:
        """Engages a KillSwitch at a specified level. Enforces Rule 15 principal separation."""
        self._ensure_table()
        if activated_by in ("AGENT", "AI_EMPLOYEE", "MODEL", "SYSTEM_AGENT") or activated_by.startswith(("agt_", "ai_emp_")):
            raise PermissionError(f"Rule 15 Violation: Principal '{activated_by}' cannot engage kill switch")

        scope_tid = self._resolve_scope_tenant(level, tenant_id)
        scope_cid = str(company_id or "*")
        switch_id = self._make_switch_id(level, scope_tid, target_id)
        now = time.time()
        with db.get_connection() as conn:
            conn.execute("""
                INSERT INTO enterprise_killswitch_matrix (
                    switch_id, level, target_id, tenant_id, company_id, reason, activated_by, activated_at, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT (switch_id) DO UPDATE SET
                    level = EXCLUDED.level,
                    target_id = EXCLUDED.target_id,
                    tenant_id = EXCLUDED.tenant_id,
                    company_id = EXCLUDED.company_id,
                    reason = EXCLUDED.reason,
                    activated_by = EXCLUDED.activated_by,
                    activated_at = EXCLUDED.activated_at,
                    is_active = 1
            """, (switch_id, level, target_id, scope_tid, scope_cid, reason, activated_by, now))
            conn.commit()
            try:
                from .observability_stack import sre_metrics
                sre_metrics.inc_counter("zonata_killswitch_activations_total")
            except Exception:
                pass
            logger.warning(f"KILLSWITCH ENGAGED: Level={level}, Tenant={scope_tid}, Target={target_id}, Reason={reason}")
            return switch_id

    def engage(self, level: str, target_id: str, reason: str, engaged_by: str = "HUMAN_OWNER", tenant_id: Optional[str] = None, company_id: Optional[str] = None) -> str:
        """Alias for activate."""
        return self.activate(level=level, target_id=target_id, reason=reason, activated_by=engaged_by, tenant_id=tenant_id, company_id=company_id)

    def deactivate(
        self,
        switch_id_or_level: str,
        target_id: Optional[str] = None,
        deactivated_by: str = "HUMAN_OWNER",
        tenant_id: Optional[str] = None,
    ) -> bool:
        """Disengages an active KillSwitch scoped to tenant_id. Enforces Rule 15."""
        self._ensure_table()
        if deactivated_by in ("AGENT", "AI_EMPLOYEE", "MODEL", "SYSTEM_AGENT") or deactivated_by.startswith(("agt_", "ai_emp_")):
            raise PermissionError(f"Rule 15 Violation: Principal '{deactivated_by}' cannot disengage kill switch")

        scope_tid = str(tenant_id if tenant_id is not None else self.tenant_id or "*")
        now = time.time()
        with db.get_connection() as conn:
            if scope_tid != "*":
                if target_id is not None:
                    res = conn.execute("""
                        UPDATE enterprise_killswitch_matrix
                        SET is_active = 0, deactivated_at = ?, deactivated_by = ?
                        WHERE level = ? AND (target_id = ? OR target_id = '*') AND (tenant_id = ? OR tenant_id = '*') AND is_active = 1
                    """, (now, deactivated_by, switch_id_or_level, target_id, scope_tid))
                else:
                    res = conn.execute("""
                        UPDATE enterprise_killswitch_matrix
                        SET is_active = 0, deactivated_at = ?, deactivated_by = ?
                        WHERE (switch_id = ? OR level = ?) AND (tenant_id = ? OR tenant_id = '*') AND is_active = 1
                    """, (now, deactivated_by, switch_id_or_level, switch_id_or_level, scope_tid))
            else:
                if target_id is not None:
                    res = conn.execute("""
                        UPDATE enterprise_killswitch_matrix
                        SET is_active = 0, deactivated_at = ?, deactivated_by = ?
                        WHERE level = ? AND (target_id = ? OR target_id = '*') AND is_active = 1
                    """, (now, deactivated_by, switch_id_or_level, target_id))
                else:
                    res = conn.execute("""
                        UPDATE enterprise_killswitch_matrix
                        SET is_active = 0, deactivated_at = ?, deactivated_by = ?
                        WHERE (switch_id = ? OR level = ?) AND is_active = 1
                    """, (now, deactivated_by, switch_id_or_level, switch_id_or_level))
            conn.commit()
            return res.rowcount > 0

    def disengage(
        self,
        switch_id_or_level: str,
        target_id: Optional[str] = None,
        disengaged_by: str = "HUMAN_OWNER",
        tenant_id: Optional[str] = None,
    ) -> bool:
        """Alias for deactivate."""
        return self.deactivate(switch_id_or_level=switch_id_or_level, target_id=target_id, deactivated_by=disengaged_by, tenant_id=tenant_id)

    def is_activated(self, level: str, target_id: Optional[str] = None, tenant_id: Optional[str] = None) -> bool:
        """Checks if a KillSwitch is currently active at level (scoped to tenant)."""
        self._ensure_table()
        scope_tid = self._resolve_scope_tenant(level, tenant_id)
        with db.get_connection() as conn:
            if scope_tid != "*":
                if target_id and target_id != "*":
                    row = conn.execute("""
                        SELECT 1 FROM enterprise_killswitch_matrix
                        WHERE level = ? AND (target_id = ? OR target_id = '*') AND (tenant_id = ? OR tenant_id = '*') AND is_active = 1
                    """, (level, target_id, scope_tid)).fetchone()
                else:
                    row = conn.execute("""
                        SELECT 1 FROM enterprise_killswitch_matrix
                        WHERE level = ? AND (tenant_id = ? OR tenant_id = '*') AND is_active = 1
                    """, (level, scope_tid)).fetchone()
            else:
                if target_id and target_id != "*":
                    row = conn.execute("""
                        SELECT 1 FROM enterprise_killswitch_matrix
                        WHERE level = ? AND (target_id = ? OR target_id = '*') AND is_active = 1
                    """, (level, target_id)).fetchone()
                else:
                    row = conn.execute("""
                        SELECT 1 FROM enterprise_killswitch_matrix
                        WHERE level = ? AND is_active = 1
                    """, (level,)).fetchone()
            return bool(row) and bool(row[0])

    def is_engaged(self, level: str, target_id: Optional[str] = None, tenant_id: Optional[str] = None) -> bool:
        """Alias for is_activated."""
        return self.is_activated(level, target_id, tenant_id=tenant_id)

    def assert_can_execute(
        self,
        company_id: Optional[str] = None,
        session_id: Optional[str] = None,
        execution_id: Optional[str] = None,
        domain: Optional[str] = None,
        agent_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        tool_id: Optional[str] = None,
        mission_id: Optional[str] = None,
        integration_id: Optional[str] = None,
        model_provider: Optional[str] = None,
        browser_terminal: bool = False,
        finance: bool = False,
        external_communication: bool = False,
    ):
        """
        Evaluates all kill-switch scopes (works with AI runtime down).
        Raises KillSwitchEngagedException immediately if any matching level is active.
        """
        self._ensure_table()
        with db.get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM enterprise_killswitch_matrix WHERE is_active = 1"
            ).fetchall()

            for r in rows:
                lvl = r["level"]
                tgt = r["target_id"]
                reason = r["reason"]
                row_tid = r["tenant_id"] if "tenant_id" in r.keys() else "*"

                if lvl in (KillSwitchLevel.GLOBAL, KillSwitchLevel.PLATFORM):
                    raise KillSwitchEngagedException(f"{lvl} KillSwitch active: {reason}")
                if row_tid != "*" and self.tenant_id != "*" and row_tid != self.tenant_id:
                    continue
                if lvl == KillSwitchLevel.TENANT and tgt in (self.tenant_id, "*"):
                    raise KillSwitchEngagedException(f"TENANT KillSwitch active for '{self.tenant_id}': {reason}")
                if lvl == KillSwitchLevel.COMPANY and company_id and tgt in (company_id, "*"):
                    raise KillSwitchEngagedException(f"COMPANY KillSwitch active for '{company_id}': {reason}")
                if lvl == KillSwitchLevel.SESSION and session_id and tgt in (session_id, "*"):
                    raise KillSwitchEngagedException(f"SESSION KillSwitch active for '{session_id}': {reason}")
                if lvl == KillSwitchLevel.EXECUTION and execution_id and tgt in (execution_id, "*"):
                    raise KillSwitchEngagedException(f"EXECUTION KillSwitch active for '{execution_id}': {reason}")
                if lvl == KillSwitchLevel.MISSION and mission_id and tgt in (mission_id, "*"):
                    raise KillSwitchEngagedException(f"MISSION KillSwitch active for '{mission_id}': {reason}")
                if lvl == KillSwitchLevel.DOMAIN and domain and tgt in (domain, "*"):
                    raise KillSwitchEngagedException(f"DOMAIN KillSwitch active for '{domain}': {reason}")
                if lvl == KillSwitchLevel.AGENT and agent_id and tgt in (agent_id, "*"):
                    raise KillSwitchEngagedException(f"AGENT KillSwitch active for '{agent_id}': {reason}")
                if lvl == KillSwitchLevel.EMPLOYEE and employee_id and tgt in (employee_id, "*"):
                    raise KillSwitchEngagedException(f"EMPLOYEE KillSwitch active for '{employee_id}': {reason}")
                if lvl == KillSwitchLevel.TOOL and tool_id and tgt in (tool_id, "*"):
                    raise KillSwitchEngagedException(f"TOOL KillSwitch active for '{tool_id}': {reason}")
                if lvl == KillSwitchLevel.INTEGRATION and integration_id and tgt in (integration_id, "*"):
                    raise KillSwitchEngagedException(f"INTEGRATION KillSwitch active for '{integration_id}': {reason}")
                if lvl == KillSwitchLevel.MODEL_PROVIDER and model_provider and tgt in (model_provider, "*"):
                    raise KillSwitchEngagedException(f"MODEL_PROVIDER KillSwitch active for '{model_provider}': {reason}")
                if lvl == KillSwitchLevel.BROWSER_TERMINAL and browser_terminal and tgt in (self.tenant_id, company_id or "", "*"):
                    raise KillSwitchEngagedException(f"BROWSER_TERMINAL KillSwitch active: {reason}")
                if lvl == KillSwitchLevel.FINANCE and finance and tgt in (self.tenant_id, company_id or "", "*"):
                    raise KillSwitchEngagedException(f"FINANCE KillSwitch active: {reason}")
                if lvl == KillSwitchLevel.EXTERNAL_COMMUNICATION and external_communication and tgt in (self.tenant_id, company_id or "", "*"):
                    raise KillSwitchEngagedException(f"EXTERNAL_COMMUNICATION KillSwitch active: {reason}")
