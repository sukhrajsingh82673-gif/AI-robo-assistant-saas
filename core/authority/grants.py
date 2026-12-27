"""ZONATA AuthorityGateway — Scoped, Revocable, Non-Transferable Grants (Step 2).

Issues short-lived authority grants bound strictly to:
  (tenant_id, identity_id, operation, resource, expires_at).
Enforces:
- No self-granted permissions (granter_id != grantee_id for AI/governed actors).
- Revocation takes effect immediately.
- Non-transferable (wrong identity or tenant fails closed).
- Logged in-memory + optional EvidenceLedger hook.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from core.authority.types import GOVERNED_PRINCIPAL_TYPES, PrincipalType, Rule15Violation
from core.db import db


@dataclass(frozen=True)
class AuthorityGrant:
    grant_id: str
    tenant_id: str
    identity_id: str
    operation: str
    resource: str
    granted_by: str
    granted_by_type: str
    issued_at: float
    expires_at: float
    revoked: bool = False
    revoked_reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class AuthorityGateway:
    """Issues, verifies, and revokes scoped non-transferable authority grants."""

    def __init__(self, *, persist: bool = True) -> None:
        self._persist = persist
        self._grants: Dict[str, AuthorityGrant] = {}
        self._audit_log: List[Dict[str, Any]] = []

    def _ensure_table(self) -> None:
        if not self._persist:
            return
        with db.get_connection() as conn:
            if db.pg_tables_ready(conn, "authority_grants"):
                return
            conn.execute("""
                CREATE TABLE IF NOT EXISTS authority_grants (
                    grant_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    identity_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    granted_by TEXT NOT NULL,
                    granted_by_type TEXT NOT NULL,
                    issued_at DOUBLE PRECISION NOT NULL,
                    expires_at DOUBLE PRECISION NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    revoked_reason TEXT NOT NULL DEFAULT '',
                    revoked_by TEXT NOT NULL DEFAULT '',
                    revoked_at DOUBLE PRECISION,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                )
            """)
            conn.commit()

    def _load_grant(self, grant_id: str) -> Optional[AuthorityGrant]:
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT grant_id, tenant_id, identity_id, operation, resource,
                           granted_by, granted_by_type, issued_at, expires_at,
                           revoked, revoked_reason, metadata_json
                    FROM authority_grants WHERE grant_id = ?
                    """,
                    (grant_id,),
                ).fetchone()
            if row:
                return AuthorityGrant(
                    grant_id=row[0], tenant_id=row[1], identity_id=row[2],
                    operation=row[3], resource=row[4], granted_by=row[5],
                    granted_by_type=row[6], issued_at=float(row[7]), expires_at=float(row[8]),
                    revoked=bool(row[9]), revoked_reason=row[10] or "",
                    metadata=json.loads(row[11] or "{}"),
                )
        return self._grants.get(grant_id)

    def issue_grant(
        self,
        *,
        tenant_id: str,
        identity_id: str,
        operation: str,
        resource: str,
        granted_by: str,
        granted_by_type: str = PrincipalType.OWNER.value,
        ttl_seconds: float = 300.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AuthorityGrant:
        if not tenant_id or not identity_id or not operation or not resource:
            raise ValueError("tenant_id, identity_id, operation, and resource are mandatory")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        governed = {p.value for p in GOVERNED_PRINCIPAL_TYPES}
        if granted_by == identity_id and granted_by_type in governed:
            raise Rule15Violation(f"Self-grant refused: '{identity_id}' ({granted_by_type}) cannot grant authority to itself.")
        if granted_by_type in governed:
            raise Rule15Violation(f"AI/governed principal '{granted_by}' ({granted_by_type}) cannot issue authority grants.")

        now = time.time()
        grant = AuthorityGrant(
            grant_id=f"grt_{secrets.token_hex(12)}",
            tenant_id=tenant_id,
            identity_id=identity_id,
            operation=operation,
            resource=resource,
            granted_by=granted_by,
            granted_by_type=granted_by_type,
            issued_at=now,
            expires_at=now + ttl_seconds,
            metadata=dict(metadata or {}),
        )
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO authority_grants (
                        grant_id, tenant_id, identity_id, operation, resource,
                        granted_by, granted_by_type, issued_at, expires_at,
                        revoked, revoked_reason, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?)
                    """,
                    (
                        grant.grant_id, grant.tenant_id, grant.identity_id, grant.operation,
                        grant.resource, grant.granted_by, grant.granted_by_type,
                        grant.issued_at, grant.expires_at, json.dumps(grant.metadata),
                    ),
                )
                conn.commit()
        self._grants[grant.grant_id] = grant
        self._audit_log.append({"event": "GRANT_ISSUED", "grant_id": grant.grant_id, "tenant_id": tenant_id, "at": now})
        return grant

    def revoke_grant(self, grant_id: str, *, tenant_id: str, revoked_by: str, reason: str = "revoked") -> bool:
        grant = self._load_grant(grant_id)
        if not grant or grant.tenant_id != tenant_id:
            return False
        now = time.time()
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                conn.execute(
                    """
                    UPDATE authority_grants
                    SET revoked = 1, revoked_reason = ?, revoked_by = ?, revoked_at = ?
                    WHERE grant_id = ? AND tenant_id = ?
                    """,
                    (reason, revoked_by, now, grant_id, tenant_id),
                )
                conn.commit()
        self._grants[grant_id] = AuthorityGrant(
            grant_id=grant.grant_id,
            tenant_id=grant.tenant_id,
            identity_id=grant.identity_id,
            operation=grant.operation,
            resource=grant.resource,
            granted_by=grant.granted_by,
            granted_by_type=grant.granted_by_type,
            issued_at=grant.issued_at,
            expires_at=grant.expires_at,
            revoked=True,
            revoked_reason=reason,
            metadata=grant.metadata,
        )
        self._audit_log.append({"event": "GRANT_REVOKED", "grant_id": grant_id, "tenant_id": tenant_id, "by": revoked_by, "at": now})
        return True

    def verify_grant(
        self,
        grant_id: str,
        *,
        tenant_id: str,
        identity_id: str,
        operation: str,
        resource: str,
        now: Optional[float] = None,
    ) -> Tuple[bool, str]:
        grant = self._load_grant(grant_id)
        if not grant:
            return False, "GRANT_NOT_FOUND"
        if grant.revoked:
            return False, "GRANT_REVOKED"
        if grant.tenant_id != tenant_id:
            return False, "CROSS_TENANT_DENIED"
        if grant.identity_id != identity_id:
            return False, "GRANT_NON_TRANSFERABLE"
        if grant.operation != operation:
            return False, "OPERATION_MISMATCH"
        if grant.resource != resource:
            return False, "RESOURCE_MISMATCH"
        ts = time.time() if now is None else now
        if ts > grant.expires_at:
            return False, "GRANT_EXPIRED"
        return True, "GRANT_VALID"

    def audit_log(self, tenant_id: str) -> List[Dict[str, Any]]:
        return [e for e in self._audit_log if e.get("tenant_id") == tenant_id]


authority_gateway = AuthorityGateway()
