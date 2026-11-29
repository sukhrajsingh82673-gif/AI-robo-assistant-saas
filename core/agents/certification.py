"""ZONATA Sovereign Core — Agent Factory Certification Gate.

Implements OpenCode Step 2E (Requirement 4):
- Every agent spec must reference its certification status: test records proving it
  completed qualification tasks in sandbox before deployment to a company.
- Uncertified agents cannot run above SHADOW (conservative by default, Rule 19).
"""

from __future__ import annotations
import json
import time
from typing import Any, Dict, List, Optional, Tuple
from core.db import db, tenant_scoped_class
from core.authority.types import AutonomyLevel


class AgentCertificationStatus:
    CERTIFIED = "CERTIFIED"
    UNCERTIFIED = "UNCERTIFIED"
    REVOKED = "REVOKED"


@tenant_scoped_class
class AgentCertificationService:
    """Manages agent certification status and qualification records."""

    def _ensure_table(self, conn) -> None:
        if db.is_postgresql():
            return
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_company_certifications (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                company_id TEXT NOT NULL,
                certification_status TEXT NOT NULL DEFAULT 'UNCERTIFIED',
                qualification_task_id TEXT,
                test_records JSON NOT NULL DEFAULT '[]',
                certified_at REAL,
                certified_by TEXT,
                created_at REAL NOT NULL,
                UNIQUE(agent_id, tenant_id, company_id)
            )
            """
        )

    def is_certified(
        self,
        agent_id: str,
        tenant_id: str,
        company_id: str,
        spec: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str, List[Dict[str, Any]]]:
        """Checks whether an agent is certified to operate autonomously.

        Returns (is_certified, status, qualification_records).

        A declarative spec can never certify itself. Only a persisted
        qualification record created by the harness is authoritative.
        """
        try:
            with db.get_connection() as conn:
                self._ensure_table(conn)
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT certification_status, test_records, certified_at
                    FROM agent_company_certifications
                    WHERE agent_id = ? AND tenant_id = ? AND company_id = ?
                    LIMIT 1
                    """,
                    (agent_id, tenant_id, company_id),
                )
                row = cur.fetchone()
                if row:
                    status = str(row[0]).upper()
                    records = json.loads(row[1]) if isinstance(row[1], str) else (row[1] or [])
                    if status == AgentCertificationStatus.CERTIFIED:
                        return True, AgentCertificationStatus.CERTIFIED, records
                    return False, status, records
        except Exception as e:
            return False, f"UNCERTIFIED_LOOKUP_FAILED: {e}", []

        return False, AgentCertificationStatus.UNCERTIFIED, []

    def record_certification(
        self,
        agent_id: str,
        tenant_id: str,
        company_id: str,
        status: str,
        test_records: List[Dict[str, Any]],
        certified_by: str = "system_qualification_harness",
        qualification_task_id: Optional[str] = None,
    ) -> None:
        """Records or updates an agent's company-scoped qualification and certification record."""
        now = time.time()
        rec_json = json.dumps(test_records)
        with db.get_connection() as conn:
            self._ensure_table(conn)
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO agent_company_certifications (
                    id, agent_id, tenant_id, company_id, certification_status,
                    qualification_task_id, test_records, certified_at,
                    certified_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id, tenant_id, company_id) DO UPDATE SET
                    certification_status = excluded.certification_status,
                    qualification_task_id = excluded.qualification_task_id,
                    test_records = excluded.test_records,
                    certified_at = excluded.certified_at,
                    certified_by = excluded.certified_by
                """,
                (
                    f"cert_{tenant_id}_{company_id}_{agent_id}", agent_id, tenant_id, company_id,
                    status, qualification_task_id, rec_json, now, certified_by, now,
                ),
            )
            conn.commit()

    def enforce_autonomy_ceiling(
        self,
        requested_autonomy: AutonomyLevel,
        agent_id: str,
        tenant_id: str,
        company_id: str,
        spec: Optional[Dict[str, Any]] = None,
    ) -> Tuple[AutonomyLevel, Optional[str]]:
        """Clamps autonomy level to SHADOW if the agent is not certified."""
        certified, status, _ = self.is_certified(
            agent_id=agent_id, tenant_id=tenant_id, company_id=company_id, spec=spec
        )
        if not certified:
            # Rule 19: Uncertified agents cannot run above SHADOW
            return AutonomyLevel.SHADOW, f"Agent '{agent_id}' is {status}; autonomy clamped to SHADOW"
        return requested_autonomy, None


certification_service = AgentCertificationService()
