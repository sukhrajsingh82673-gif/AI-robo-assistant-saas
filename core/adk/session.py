"""ZONATA Sovereign Core — Google ADK Session State Service.

Implements OpenCode Step 4F (Rule 36 Payload Confidentiality & Multi-Tenant RLS):
Provides multi-tenant session state persistence for hierarchical agent teams.
Encrypts session message histories with per-tenant KMS keys to guarantee
zero plaintext sensitive data exposure in database rows.
"""

from __future__ import annotations
import base64
import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from core.ports.base import PortStatus
from core.ports.kms import resolve_kms_provider, KeyManagementPort

logger = logging.getLogger(__name__)


class SessionAccessDenied(PermissionError):
    """Raised when cross-tenant session access is attempted."""
    pass


class ADKSession:
    def __init__(
        self,
        session_id: str,
        tenant_id: str,
        company_id: str,
        topology_version: str = "1.0.0",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.session_id = session_id
        self.tenant_id = tenant_id
        self.company_id = company_id
        self.topology_version = topology_version
        self.messages: List[Dict[str, Any]] = []
        self.metadata = metadata or {}
        self.created_at = time.time()
        self.is_active = True

    def add_message(self, role: str, content: str, agent_id: str, is_untrusted: bool = False):
        self.messages.append({
            "role": role,
            "content": content,
            "agent_id": agent_id,
            "is_untrusted": is_untrusted,
            "timestamp": time.time(),
        })

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "company_id": self.company_id,
            "topology_version": self.topology_version,
            "messages": self.messages,
            "metadata": self.metadata,
            "created_at": self.created_at,
            "is_active": self.is_active,
        }


class ZonataADKSessionService:
    """Manages multi-tenant encrypted sessions for ADK hierarchical teams."""

    def __init__(self, kms: Optional[KeyManagementPort] = None):
        self._kms = kms or resolve_kms_provider()
        self._encrypted_sessions: Dict[str, Tuple[bytes, str, str]] = {}
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        try:
            from core.db import db
            with db.get_connection() as conn:
                if not db.pg_tables_ready(conn, "adk_sessions"):
                    conn.execute("""
                    CREATE TABLE IF NOT EXISTS adk_sessions (
                        session_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        company_id TEXT NOT NULL,
                        ciphertext_b64 TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    );
                    """)
                    conn.commit()
        except Exception:
            pass

    def create_session(
        self,
        session_id: str,
        tenant_id: str,
        company_id: str,
        topology_version: str = "1.0.0",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ADKSession:
        session = ADKSession(
            session_id=session_id,
            tenant_id=tenant_id,
            company_id=company_id,
            topology_version=topology_version,
            metadata=metadata,
        )
        self.save_session(session)
        return session

    def save_session(self, session: ADKSession) -> None:
        """Encrypts session payload via KMS envelope encryption and persists (Rule 36)."""
        existing = self._encrypted_sessions.get(session.session_id)
        if existing is not None:
            _, owner_t, owner_c = existing
            if owner_t != session.tenant_id or owner_c != session.company_id:
                raise SessionAccessDenied(f"Cross-tenant overwrite rejected for session '{session.session_id}'")

        session_json = json.dumps(session.to_dict()).encode("utf-8")
        probe = self._kms.probe()
        if probe.status not in (PortStatus.OK, PortStatus.SANDBOX):
            raise RuntimeError("Rule 36 Violation: KMS envelope encryption is not operational")

        kms_res, ciphertext = self._kms.encrypt(
            plaintext=session_json,
            context={"tenant_id": session.tenant_id, "company_id": session.company_id},
        )
        if kms_res.status not in (PortStatus.OK, PortStatus.SANDBOX):
            raise RuntimeError("KMS encryption failed")

        try:
            from core.db import db, tenant_scope
            b64_cipher = base64.b64encode(ciphertext).decode("ascii")
            with tenant_scope(session.tenant_id, session.company_id):
                with db.get_connection() as conn:
                    cur = conn.execute(
                        """
                        INSERT INTO adk_sessions (session_id, tenant_id, company_id, ciphertext_b64, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT (session_id) DO UPDATE SET
                            ciphertext_b64 = EXCLUDED.ciphertext_b64,
                            updated_at = EXCLUDED.updated_at
                        WHERE adk_sessions.tenant_id = EXCLUDED.tenant_id
                          AND adk_sessions.company_id = EXCLUDED.company_id
                        """,
                        (session.session_id, session.tenant_id, session.company_id, b64_cipher, time.time()),
                    )
                    if getattr(cur, "rowcount", 1) == 0:
                        raise SessionAccessDenied(f"Cross-tenant overwrite rejected for session '{session.session_id}'")
                    conn.commit()
        except SessionAccessDenied:
            raise
        except Exception as exc:
            logger.warning(f"ADK session DB save deferred ({type(exc).__name__}): {exc}")

        self._encrypted_sessions[session.session_id] = (
            ciphertext,
            session.tenant_id,
            session.company_id,
        )

    def get_session(
        self,
        session_id: str,
        tenant_id: str,
        company_id: str,
    ) -> Optional[ADKSession]:
        """Retrieves and decrypts session state with strict multi-tenant validation."""
        entry = self._encrypted_sessions.get(session_id)
        if entry is None:
            try:
                from core.db import db, tenant_scope
                with tenant_scope(tenant_id, company_id):
                    with db.get_connection() as conn:
                        row = conn.execute(
                            "SELECT ciphertext_b64, tenant_id, company_id FROM adk_sessions WHERE session_id = ? AND tenant_id = ? AND company_id = ?",
                            (session_id, tenant_id, company_id),
                        ).fetchone()
                        if row:
                            entry = (base64.b64decode(row[0].encode("ascii")), row[1], row[2])
            except Exception as exc:
                logger.warning(f"ADK session DB load failed ({type(exc).__name__}): {exc}")
                entry = None

        if entry is None:
            return None

        ciphertext, owner_tenant, owner_company = entry
        if owner_tenant != tenant_id or owner_company != company_id:
            logger.warning(f"Cross-tenant access attempt to session {session_id} by tenant {tenant_id}")
            return None

        kms_res, plaintext = self._kms.decrypt(
            ciphertext,
            context={"tenant_id": tenant_id, "company_id": company_id},
        )
        if kms_res.status not in (PortStatus.OK, PortStatus.SANDBOX):
            raise RuntimeError("KMS decryption failed")

        data = json.loads(plaintext.decode("utf-8"))
        session = ADKSession(
            session_id=data["session_id"],
            tenant_id=data["tenant_id"],
            company_id=data["company_id"],
            topology_version=data.get("topology_version", "1.0.0"),
            metadata=data.get("metadata", {}),
        )
        session.messages = data.get("messages", [])
        session.created_at = data.get("created_at", time.time())
        session.is_active = data.get("is_active", True)
        return session


adk_session_service = ZonataADKSessionService()
