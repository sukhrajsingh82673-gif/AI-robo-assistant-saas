"""ZONATA AuthorityGateway — Scoped, Revocable, Non-Transferable, Single-Use Grants (Step 2).

Issues short-lived authority grants bound strictly to:
  (tenant_id, identity_id, operation, resource, expires_at).
Enforces:
- No self-granted permissions (granter_id != grantee_id for AI/governed actors).
- Revocation takes effect immediately.
- Single-use atomic CAS consumption (one grant = one execution; safe under parallel races).
- Non-transferable (wrong identity or tenant fails closed).
- Logged in-memory + optional EvidenceLedger hook.
"""

from __future__ import annotations

import json
import pathlib
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from core.authority.types import GOVERNED_PRINCIPAL_TYPES, PrincipalType, Rule15Violation
from core.db import db

_GRANT_LOCK = threading.RLock()
_GRANT_SCHEMA_READY: set = set()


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
    used_at: Optional[float] = None
    used_by_action_id: str = ""
    single_use: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)


class AuthorityGateway:
    """Issues, verifies, atomically consumes, and revokes scoped single-use authority grants."""

    def __init__(self, *, persist: bool = True) -> None:
        self._persist = persist
        self._grants: Dict[str, AuthorityGrant] = {}
        self._audit_log: List[Dict[str, Any]] = []

    def _ensure_table(self) -> None:
        if not self._persist:
            return
        db_key = getattr(db, "db_path", None) or ("postgresql" if db.is_postgresql() else "default")
        if db_key in _GRANT_SCHEMA_READY:
            return
        with _GRANT_LOCK:
            if db_key in _GRANT_SCHEMA_READY:
                return
            if db.is_postgresql():
                with db.get_connection() as conn:
                    if not db.pg_tables_ready(conn, "authority_grants"):
                        sql_path = (
                            pathlib.Path(__file__).resolve().parent.parent.parent
                            / "migrations"
                            / "pg"
                            / "0050_step2_authority_grants.sql"
                        )
                        conn.execute(sql_path.read_text(encoding="utf-8"))
                        conn.commit()
                _GRANT_SCHEMA_READY.add(db_key)
                return
            with db.get_connection() as conn:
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
                        used_at DOUBLE PRECISION,
                        used_by_action_id TEXT NOT NULL DEFAULT '',
                        single_use INTEGER NOT NULL DEFAULT 1,
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    )
                """)
                # Additive upgrade for pre-existing SQLite databases
                for col_sql in (
                    "ALTER TABLE authority_grants ADD COLUMN used_at DOUBLE PRECISION",
                    "ALTER TABLE authority_grants ADD COLUMN used_by_action_id TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE authority_grants ADD COLUMN single_use INTEGER NOT NULL DEFAULT 1",
                ):
                    try:
                        conn.execute(col_sql)
                    except Exception:
                        pass
                conn.commit()
            _GRANT_SCHEMA_READY.add(db_key)

    def _load_grant(self, grant_id: str) -> Optional[AuthorityGrant]:
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT grant_id, tenant_id, identity_id, operation, resource,
                           granted_by, granted_by_type, issued_at, expires_at,
                           revoked, revoked_reason, used_at, used_by_action_id,
                           single_use, metadata_json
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
                    used_at=float(row[11]) if row[11] is not None else None,
                    used_by_action_id=row[12] or "",
                    single_use=bool(row[13]) if row[13] is not None else True,
                    metadata=json.loads(row[14] or "{}"),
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
        single_use: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AuthorityGrant:
        if not tenant_id or not identity_id or not operation or not resource:
            raise ValueError("tenant_id, identity_id, operation, and resource are mandatory")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        g_type_up = str(granted_by_type or "").strip().upper()
        human_grantor_types = {"HUMAN", "OWNER", "BOARD"}
        if g_type_up not in human_grantor_types:
            if granted_by == identity_id:
                raise Rule15Violation(f"Self-grant refused: '{identity_id}' ({granted_by_type}) cannot grant authority to itself.")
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
            single_use=bool(single_use),
            metadata=dict(metadata or {}),
        )
        if self._persist:
            self._ensure_table()
            with _GRANT_LOCK, db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO authority_grants (
                        grant_id, tenant_id, identity_id, operation, resource,
                        granted_by, granted_by_type, issued_at, expires_at,
                        revoked, revoked_reason, used_at, used_by_action_id,
                        single_use, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', NULL, '', ?, ?)
                    """,
                    (
                        grant.grant_id, grant.tenant_id, grant.identity_id, grant.operation,
                        grant.resource, grant.granted_by, grant.granted_by_type,
                        grant.issued_at, grant.expires_at, int(grant.single_use),
                        json.dumps(grant.metadata),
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
            with _GRANT_LOCK, db.get_connection() as conn:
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
            used_at=grant.used_at,
            used_by_action_id=grant.used_by_action_id,
            single_use=grant.single_use,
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
        if grant.single_use and grant.used_at is not None:
            return False, "GRANT_ALREADY_USED"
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

    def consume_grant(
        self,
        grant_id: str,
        *,
        tenant_id: str,
        identity_id: str,
        operation: str,
        resource: str,
        action_id: str,
        now: Optional[float] = None,
    ) -> Tuple[bool, str]:
        """Atomically verify and mark a single-use grant consumed (CAS).

        Under concurrent callers on SQLite (lock) or PostgreSQL 16 (row lock),
        exactly one caller succeeds and receives ``(True, "GRANT_CONSUMED")``.
        """
        ts = time.time() if now is None else now
        with _GRANT_LOCK:
            ok, code = self.verify_grant(
                grant_id,
                tenant_id=tenant_id,
                identity_id=identity_id,
                operation=operation,
                resource=resource,
                now=ts,
            )
            if not ok:
                return False, code

            grant = self._load_grant(grant_id)
            if not grant:
                return False, "GRANT_NOT_FOUND"
            if not grant.single_use:
                return True, "GRANT_VALID"

            if self._persist:
                self._ensure_table()
                with db.get_connection() as conn:
                    cur = conn.execute(
                        """
                        UPDATE authority_grants
                        SET used_at = ?, used_by_action_id = ?
                        WHERE grant_id = ?
                          AND tenant_id = ?
                          AND identity_id = ?
                          AND operation = ?
                          AND resource = ?
                          AND revoked = 0
                          AND used_at IS NULL
                          AND expires_at >= ?
                        """,
                        (ts, action_id, grant_id, tenant_id, identity_id, operation, resource, ts),
                    )
                    conn.commit()
                    if (cur.rowcount or 0) != 1:
                        return False, "GRANT_ALREADY_USED"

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
                revoked=grant.revoked,
                revoked_reason=grant.revoked_reason,
                used_at=ts,
                used_by_action_id=action_id,
                single_use=grant.single_use,
                metadata=grant.metadata,
            )
            self._audit_log.append({
                "event": "GRANT_CONSUMED",
                "grant_id": grant_id,
                "tenant_id": tenant_id,
                "action_id": action_id,
                "at": ts,
            })
            return True, "GRANT_CONSUMED"

    def find_active_grant_for_approval(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        operation: Optional[str] = None,
        resource: Optional[str] = None,
    ) -> Optional[AuthorityGrant]:
        """Find an unconsumed, unrevoked, unexpired grant issued for ``approval_id``.

        Used by automated durable mission resume so the human owner never has to
        copy/paste a ``grant_id`` after approving in the app. Still enforces every
        grant scope check (tenant, expiry, revocation, single-use, operation, resource).
        """
        if not tenant_id or not approval_id:
            return None
        now = time.time()
        candidates: List[AuthorityGrant] = []
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT grant_id, tenant_id, identity_id, operation, resource,
                           granted_by, granted_by_type, issued_at, expires_at,
                           revoked, revoked_reason, used_at, used_by_action_id,
                           single_use, metadata_json
                    FROM authority_grants
                    WHERE tenant_id = ? AND revoked = 0 AND used_at IS NULL AND expires_at > ?
                    ORDER BY issued_at DESC
                    """,
                    (tenant_id, now),
                ).fetchall()
            for row in rows:
                try:
                    meta = json.loads(row[14] or "{}")
                except Exception:
                    meta = {}
                if meta.get("approval_id") != approval_id:
                    continue
                candidates.append(
                    AuthorityGrant(
                        grant_id=row[0], tenant_id=row[1], identity_id=row[2],
                        operation=row[3], resource=row[4], granted_by=row[5],
                        granted_by_type=row[6], issued_at=float(row[7]),
                        expires_at=float(row[8]), revoked=bool(row[9]),
                        revoked_reason=row[10] or "",
                        used_at=float(row[11]) if row[11] is not None else None,
                        used_by_action_id=row[12] or "",
                        single_use=bool(row[13]) if row[13] is not None else True,
                        metadata=meta,
                    )
                )
        else:
            for g in self._grants.values():
                if (
                    g.tenant_id == tenant_id
                    and not g.revoked
                    and g.used_at is None
                    and g.expires_at > now
                    and (g.metadata or {}).get("approval_id") == approval_id
                ):
                    candidates.append(g)
        for g in candidates:
            if operation and g.operation != operation:
                continue
            if resource and g.resource != resource:
                continue
            return g
        return None

    def inspect_grants_for_approval(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        operation: Optional[str] = None,
        resource: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Inspect all grants linked to ``approval_id`` within ``tenant_id``.

        Returns exact state so callers can safely decide whether to reissue a
        fresh short-lived grant after an outage longer than the original grant TTL:
        - ``active_grant``: first unrevoked, unconsumed, unexpired grant matching scope
        - ``has_revoked``: True if ANY grant for this approval was explicitly revoked
        - ``has_used``: True if ANY grant for this approval was already consumed
        - ``expired_grant_ids``: IDs of unrevoked, unconsumed, expired grants
        """
        result: Dict[str, Any] = {
            "active_grant": None,
            "has_revoked": False,
            "has_used": False,
            "expired_grant_ids": [],
        }
        if not tenant_id or not approval_id:
            return result
        ts = time.time() if now is None else float(now)
        all_linked: List[AuthorityGrant] = []
        if self._persist:
            self._ensure_table()
            with db.get_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT grant_id, tenant_id, identity_id, operation, resource,
                           granted_by, granted_by_type, issued_at, expires_at,
                           revoked, revoked_reason, used_at, used_by_action_id,
                           single_use, metadata_json
                    FROM authority_grants
                    WHERE tenant_id = ?
                    ORDER BY issued_at DESC
                    """,
                    (tenant_id,),
                ).fetchall()
            for row in rows:
                try:
                    meta = json.loads(row[14] or "{}")
                except Exception:
                    meta = {}
                if meta.get("approval_id") != approval_id:
                    continue
                all_linked.append(
                    AuthorityGrant(
                        grant_id=row[0], tenant_id=row[1], identity_id=row[2],
                        operation=row[3], resource=row[4], granted_by=row[5],
                        granted_by_type=row[6], issued_at=float(row[7]),
                        expires_at=float(row[8]), revoked=bool(row[9]),
                        revoked_reason=row[10] or "",
                        used_at=float(row[11]) if row[11] is not None else None,
                        used_by_action_id=row[12] or "",
                        single_use=bool(row[13]) if row[13] is not None else True,
                        metadata=meta,
                    )
                )
        else:
            for g in self._grants.values():
                if g.tenant_id == tenant_id and (g.metadata or {}).get("approval_id") == approval_id:
                    all_linked.append(g)

        for g in all_linked:
            if g.revoked:
                result["has_revoked"] = True
                continue
            if g.used_at is not None:
                result["has_used"] = True
                continue
            if g.expires_at <= ts:
                result["expired_grant_ids"].append(g.grant_id)
                continue
            if result["active_grant"] is None:
                if operation and g.operation != operation:
                    continue
                if resource and g.resource != resource:
                    continue
                result["active_grant"] = g
        return result

    def audit_log(self, tenant_id: str) -> List[Dict[str, Any]]:
        return [e for e in self._audit_log if e.get("tenant_id") == tenant_id]


authority_gateway = AuthorityGateway()
