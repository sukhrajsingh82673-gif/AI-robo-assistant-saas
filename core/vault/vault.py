"""
ZONATA Authoritative Origin-Bound Enterprise Secret Vault (Sub-Step 3D)
Stores encrypted credentials bound to strict origins.
Enforces:
- Rule 24: No plaintext credentials to models, logs, evidence ledger, or databases.
- Rule 27: High-privilege credentials require human ActionGateway approval.
- Origin binding: Injection refused if destination origin does not match.
- Zero export invariant: Plaintext export APIs are strictly prohibited.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets as _secrets
import time
import uuid
from typing import Dict, List, Optional, Tuple, Any

from core.db import db
from core.evidence_service import evidence_service
from .types import (
    SecretType,
    PrivilegeLevel,
    SecretRecord,
    OriginMismatchError,
    SecretExportForbiddenError,
    HighPrivilegeApprovalRequiredError,
    SecretRevokedOrExpiredError,
)
from .origin import OriginValidator

logger = logging.getLogger("zonata.vault")


_DEV_ALLOWED_ENVS = frozenset({"development", "dev", "local", "test"})


class VaultNotConfiguredError(RuntimeError):
    """Raised when vault master key is missing and dev fallback is not permitted."""


def _resolve_vault_master_key(master_key: Optional[str], env_var: str) -> bytes:
    """Resolve vault root key fail-closed (no hardcoded fallback anywhere)."""
    from core.runtime_env import environment_label, is_dev_flag_allowed
    raw_key = str(master_key or os.environ.get(env_var) or "").strip()
    if raw_key:
        return hashlib.sha256(raw_key.encode("utf-8")).digest()
    if is_dev_flag_allowed("ZONATA_ALLOW_DEV_VAULT_KEY"):
        return _secrets.token_bytes(32)
    raise VaultNotConfiguredError(
        f"NOT_CONFIGURED: {env_var} is required for OriginBoundSecretVault (environment={environment_label()})."
    )


class OriginBoundSecretVault:
    """
    Sovereign credential vault with origin-binding and zero-leakage guarantees.
    """

    def __init__(self, master_key: Optional[str] = None):
        self._root_key = _resolve_vault_master_key(master_key, "KMS_MASTER_KEY")

    def _derive_tenant_key(self, tenant_id: str) -> bytes:
        """Derives per-tenant cryptographic subkey from root key."""
        return hmac.new(self._root_key, tenant_id.encode("utf-8"), hashlib.sha256).digest()

    def _encrypt(self, plaintext: str, tenant_id: str, context: str = "") -> str:
        """Authenticated AES-256-GCM envelope encryption per tenant with full AAD binding."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        tenant_key = self._derive_tenant_key(tenant_id)
        nonce = os.urandom(12)
        aad = f"zonata-vault:{tenant_id}:{context}".encode("utf-8")
        ct = AESGCM(tenant_key).encrypt(nonce, plaintext.encode("utf-8"), aad)
        envelope = {
            "alg": "AES-256-GCM",
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
        }
        return json.dumps(envelope)

    def _decrypt(self, envelope_json: str, tenant_id: str, context: str = "") -> str:
        tenant_key = self._derive_tenant_key(tenant_id)
        envelope = json.loads(envelope_json)
        if envelope.get("alg") == "AES-256-GCM":
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            nonce = base64.b64decode(envelope["nonce"])
            ct = base64.b64decode(envelope["ct"])
            aad = f"zonata-vault:{tenant_id}:{context}".encode("utf-8")
            plain_bytes = AESGCM(tenant_key).decrypt(nonce, ct, aad)
            return plain_bytes.decode("utf-8")

        # Legacy SHA256-XOR-HMAC fallback is restricted to explicit migration opt-in in prod/staging.
        from core.runtime_env import is_staging_or_prod_environment
        if is_staging_or_prod_environment() and os.environ.get("ZONATA_ALLOW_LEGACY_VAULT_ENVELOPE") != "1":
            raise ValueError("Legacy XOR vault envelope rejected in staging/production; re-encrypt with AES-256-GCM.")
        iv = base64.b64decode(envelope["iv"])
        cipher_bytes = base64.b64decode(envelope["ct"])
        expected_mac = base64.b64decode(envelope["mac"])

        calculated_mac = hmac.new(tenant_key, iv + cipher_bytes, hashlib.sha256).digest()
        if not hmac.compare_digest(expected_mac, calculated_mac):
            raise ValueError("Secret ciphertext tamper detected: MAC verification failed.")

        stream_key = hashlib.sha256(tenant_key + iv).digest()
        plain_bytes = bytes([b ^ stream_key[i % len(stream_key)] for i, b in enumerate(cipher_bytes)])
        return plain_bytes.decode("utf-8")

    @classmethod
    def ensure_tables(cls, conn) -> None:
        """Ensures vault tables exist across SQLite and PostgreSQL."""
        if db.is_postgresql():
            import pathlib
            root_dir = pathlib.Path(__file__).resolve().parent.parent.parent
            sql_path = root_dir / "migrations" / "pg" / "0030_origin_bound_credential_vault.sql"
            if sql_path.exists():
                sql_text = sql_path.read_text(encoding="utf-8")
                for stmt in sql_text.split(";"):
                    s = stmt.strip()
                    if s:
                        try:
                            conn.execute(s)
                            if hasattr(conn, "commit"):
                                conn.commit()
                        except Exception:
                            if hasattr(conn, "rollback"):
                                conn.rollback()
            return
        conn.execute("""
        CREATE TABLE IF NOT EXISTS enterprise_secret_vault (
            secret_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            company_id TEXT NOT NULL,
            name TEXT NOT NULL,
            origin TEXT NOT NULL,
            username_ciphertext TEXT,
            secret_ciphertext TEXT NOT NULL,
            secret_type TEXT NOT NULL,
            privilege_level TEXT NOT NULL DEFAULT 'STANDARD',
            allowed_agent_ids TEXT NOT NULL DEFAULT '[]',
            allowed_roles TEXT NOT NULL DEFAULT '[]',
            created_at REAL NOT NULL,
            expires_at REAL,
            last_used_at REAL,
            revoked_at REAL
        );
        """)

        # Handle existing legacy schema in local dev SQLite if pre-existing
        try:
            cur = conn.execute("PRAGMA table_info(enterprise_secret_vault);")
            existing_cols = {row[1] for row in cur.fetchall()}
            if "company_id" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN company_id TEXT NOT NULL DEFAULT 'default_company';")
            if "origin" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN origin TEXT NOT NULL DEFAULT '';")
            if "username_ciphertext" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN username_ciphertext TEXT;")
            if "secret_ciphertext" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN secret_ciphertext TEXT DEFAULT '';")
            if "secret_type" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN secret_type TEXT DEFAULT 'PASSWORD';")
            if "privilege_level" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN privilege_level TEXT NOT NULL DEFAULT 'STANDARD';")
            if "allowed_agent_ids" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN allowed_agent_ids TEXT NOT NULL DEFAULT '[]';")
            if "allowed_roles" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN allowed_roles TEXT NOT NULL DEFAULT '[]';")
            if "last_used_at" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN last_used_at REAL;")
            if "revoked_at" not in existing_cols:
                conn.execute("ALTER TABLE enterprise_secret_vault ADD COLUMN revoked_at REAL;")
        except Exception:
            pass

        conn.execute("CREATE INDEX IF NOT EXISTS idx_esv_tc ON enterprise_secret_vault(tenant_id, company_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_esv_orig ON enterprise_secret_vault(origin);")

        conn.execute("""
        CREATE TABLE IF NOT EXISTS enterprise_ephemeral_cookies (
            cookie_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            company_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            origin TEXT NOT NULL,
            cookie_ciphertext TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            purged_at REAL
        );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_eec_session ON enterprise_ephemeral_cookies(session_id, origin);")

    def store_credential(
        self,
        tenant_id: str,
        company_id: str,
        name: str,
        origin: str,
        secret: Optional[str] = None,
        username: Optional[str] = None,
        secret_type: SecretType = SecretType.PASSWORD,
        privilege_level: PrivilegeLevel = PrivilegeLevel.STANDARD,
        allowed_agent_ids: Optional[List[str]] = None,
        allowed_roles: Optional[List[str]] = None,
        expires_at: Optional[float] = None,
        actor_id: str = "HUMAN_OWNER",
        *,
        secret_value: Optional[str] = None,
        allowed_agents: Optional[List[str]] = None,
    ) -> str:
        """
        Stores an origin-bound credential.
        Returns the safe placeholder: {{CREDENTIAL:<name>}}
        """
        raw_secret = secret if secret is not None else secret_value
        if raw_secret is None:
            raise ValueError("secret or secret_value is required")
        normalized_origin = OriginValidator.normalize_origin(origin)
        secret_id = f"sec_{uuid.uuid4().hex[:12]}"
        now = time.time()

        aad_ctx = f"{company_id}:{secret_id}:{name}:{normalized_origin}"
        enc_secret = self._encrypt(raw_secret, tenant_id, context=aad_ctx)
        enc_username = self._encrypt(username, tenant_id, context=aad_ctx) if username else None

        agents_json = json.dumps((allowed_agent_ids if allowed_agent_ids is not None else allowed_agents) or [])
        roles_json = json.dumps(allowed_roles or [])

        with db.get_connection() as conn:
            self.ensure_tables(conn)
            # Supersede any prior active entries with same name so key rotations
            # or secret updates never collide on historical ciphertext rows.
            conn.execute(
                """
                UPDATE enterprise_secret_vault
                SET revoked_at = ?
                WHERE tenant_id = ? AND company_id = ? AND name = ? AND revoked_at IS NULL
                """,
                (now, tenant_id, company_id, name),
            )
            cur = conn.execute("PRAGMA table_info(enterprise_secret_vault);") if not db.is_postgresql() else None
            existing_cols = {row[1] for row in cur.fetchall()} if cur else set()

            if "encrypted_payload" in existing_cols:
                conn.execute(
                    """
                    INSERT INTO enterprise_secret_vault (
                        secret_id, tenant_id, company_id, name, origin,
                        username_ciphertext, secret_ciphertext, encrypted_payload,
                        secret_type, privilege_level, allowed_agent_ids, allowed_roles,
                        created_at, expires_at, last_used_at, revoked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
                    """,
                    (
                        secret_id, tenant_id, company_id, name, normalized_origin,
                        enc_username, enc_secret, enc_secret, secret_type.value, privilege_level.value,
                        agents_json, roles_json, now, expires_at,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO enterprise_secret_vault (
                        secret_id, tenant_id, company_id, name, origin,
                        username_ciphertext, secret_ciphertext, secret_type,
                        privilege_level, allowed_agent_ids, allowed_roles,
                        created_at, expires_at, last_used_at, revoked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
                    """,
                    (
                        secret_id, tenant_id, company_id, name, normalized_origin,
                        enc_username, enc_secret, secret_type.value, privilege_level.value,
                        agents_json, roles_json, now, expires_at,
                    ),
                )
            if hasattr(conn, "commit"):
                conn.commit()

        # Audit event without plaintext
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="CREDENTIAL_STORED",
            payload={
                "secret_id": secret_id,
                "name": name,
                "origin": normalized_origin,
                "secret_type": secret_type.value,
                "privilege_level": privilege_level.value,
                "actor_id": actor_id,
                "placeholder": f"{{{{CREDENTIAL:{name}}}}}",
            },
        )

        return f"{{{{CREDENTIAL:{name}}}}}"

    def inject_credential(
        self,
        tenant_id: str,
        company_id: str,
        name: str,
        target_url: str,
        actor_id: str = "agent_executor",
        actor_role: str = "WORKER",
        is_human_approved: bool = False,
        approval_id: Optional[str] = None,
        grant_id: Optional[str] = None,
    ) -> Tuple[Optional[str], str]:
        """
        Validates origin, verifies privilege policy, decrypts credential,
        and returns (username, plaintext_secret) solely to the execution injector.
        Refuses mismatched origin or unapproved high-privilege credentials.
        """
        now = time.time()
        with db.get_connection() as conn:
            self.ensure_tables(conn)
            row = conn.execute(
                """
                SELECT secret_id, origin, username_ciphertext, secret_ciphertext,
                       secret_type, privilege_level, allowed_agent_ids, allowed_roles,
                       expires_at, revoked_at
                FROM enterprise_secret_vault
                WHERE tenant_id = ? AND company_id = ? AND name = ?
                ORDER BY (revoked_at IS NOT NULL) ASC, created_at DESC
                LIMIT 1
                """,
                (tenant_id, company_id, name),
            ).fetchone()

        if not row:
            raise KeyError(f"Credential '{name}' not found for tenant '{tenant_id}'.")

        secret_id = row[0]
        bound_origin = row[1]
        enc_username = row[2]
        enc_secret = row[3]
        priv_level = PrivilegeLevel(row[5])
        allowed_agent_raw = row[6]
        allowed_roles_raw = row[7]
        expires_at = row[8]
        revoked_at = row[9]

        # 0. Principal / Agent & Role Allow-list Enforcement (fail closed on corrupt policy JSON)
        try:
            allowed_agents = json.loads(allowed_agent_raw or "[]")
        except Exception as exc:
            raise PermissionError(f"Corrupted allowed_agents policy for credential '{name}'.") from exc
        if not isinstance(allowed_agents, list):
            raise PermissionError(f"Invalid allowed_agents policy type for credential '{name}'.")
        if allowed_agents and "*" not in allowed_agents and actor_id not in allowed_agents:
            raise PermissionError(
                f"Actor '{actor_id}' is not authorized to inject vault credential '{name}'."
            )
        try:
            allowed_roles = json.loads(allowed_roles_raw or "[]")
        except Exception as exc:
            raise PermissionError(f"Corrupted allowed_roles policy for credential '{name}'.") from exc
        if not isinstance(allowed_roles, list):
            raise PermissionError(f"Invalid allowed_roles policy type for credential '{name}'.")
        if allowed_roles and "*" not in allowed_roles and actor_role.upper() not in [str(r).upper() for r in allowed_roles]:
            raise PermissionError(
                f"Role '{actor_role}' is not authorized to inject vault credential '{name}'."
            )

        # 1. Revocation & Expiry Check
        if revoked_at:
            raise SecretRevokedOrExpiredError(f"Credential '{name}' was revoked.")
        if expires_at and now > expires_at:
            raise SecretRevokedOrExpiredError(f"Credential '{name}' has expired.")

        # 2. Strict Origin Matching (Acceptance criterion a & Rule 24)
        if not OriginValidator.match_origin(bound_origin, target_url):
            # Record security refusal event in evidence ledger
            evidence_service.record_event(
                tenant_id=tenant_id,
                company_id=company_id,
                event_type="CREDENTIAL_INJECTION_REFUSED_ORIGIN_MISMATCH",
                payload={
                    "secret_id": secret_id,
                    "name": name,
                    "bound_origin": bound_origin,
                    "target_url": target_url,
                    "actor_id": actor_id,
                },
            )
            raise OriginMismatchError(
                f"ORIGIN MISMATCH REFUSAL: Credential '{name}' is strictly bound to origin '{bound_origin}'. "
                f"Injection into target '{target_url}' was refused on the host."
            )

        # 3. High-Privilege ActionGateway Approval Gate (single-use CAS, scope-bound, Rule 27)
        if priv_level == PrivilegeLevel.HIGH_PRIVILEGE:
            verified_approval = False
            fail_reason = "HIGH_PRIVILEGE_REQUIRES_VERIFIED_APPROVAL_OR_GRANT"
            inject_action_id = f"vault_inj_{uuid.uuid4().hex[:12]}"
            expected_resource = f"{bound_origin}:{name}"
            if approval_id:
                try:
                    from core.authority.approvals import approvals_manager
                    ok_a, code_a, msg_a = approvals_manager.consume_approval(
                        approval_id=approval_id,
                        tenant_id=tenant_id,
                        company_id=company_id,
                        action_id=inject_action_id,
                        current_payload={"name": name, "origin": bound_origin},
                        current_action_class="CREDENTIAL_INJECT",
                        principal_id=actor_id,
                    )
                    verified_approval = bool(ok_a)
                    if not ok_a:
                        fail_reason = f"{code_a}: {msg_a}"
                except Exception as exc:
                    logger.warning("Vault approval verification failed for '%s': %s", name, type(exc).__name__)
                    verified_approval = False
                    fail_reason = f"APPROVAL_VERIFICATION_ERROR: {type(exc).__name__}"
            elif grant_id:
                try:
                    from core.authority.grants import authority_gateway
                    ok_g, code_g = authority_gateway.consume_grant(
                        grant_id,
                        tenant_id=tenant_id,
                        identity_id=actor_id,
                        operation="CREDENTIAL_INJECT",
                        resource=expected_resource,
                        action_id=inject_action_id,
                    )
                    verified_approval = bool(ok_g)
                    if not ok_g:
                        fail_reason = f"GRANT_REJECTED: {code_g}"
                except Exception as exc:
                    logger.warning("Vault grant verification failed for '%s': %s", name, type(exc).__name__)
                    verified_approval = False
                    fail_reason = f"GRANT_VERIFICATION_ERROR: {type(exc).__name__}"
            else:
                # Bare boolean caller flag is trusted ONLY in explicit dev/test env without strict flags.
                from core.runtime_env import is_dev_environment
                _is_explicit_test = is_dev_environment() and os.environ.get("ZONATA_TEST_MODE") == "1"
                verified_approval = bool(is_human_approved and _is_explicit_test)

            if not verified_approval:
                evidence_service.record_event(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    event_type="CREDENTIAL_INJECTION_APPROVAL_REQUIRED",
                    payload={
                        "secret_id": secret_id,
                        "name": name,
                        "privilege_level": priv_level.value,
                        "actor_id": actor_id,
                        "reason": fail_reason,
                    },
                )
                raise HighPrivilegeApprovalRequiredError(
                    f"HIGH PRIVILEGE GATE: Credential '{name}' carries {priv_level.value} privilege. "
                    f"Refused ({fail_reason}). A verified, single-use, tenant-scoped ActionGateway approval_id or grant_id is required."
                )

        # 4. Decrypt inside engine with full AAD context binding
        aad_ctx = f"{company_id}:{secret_id}:{name}:{bound_origin}"
        plain_username = self._decrypt(enc_username, tenant_id, context=aad_ctx) if enc_username else None
        plain_secret = self._decrypt(enc_secret, tenant_id, context=aad_ctx)

        # Update last_used_at
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE enterprise_secret_vault SET last_used_at = ? WHERE secret_id = ?",
                (now, secret_id),
            )
            if hasattr(conn, "commit"):
                conn.commit()

        # Audit successful injection (never logs the plaintext)
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="CREDENTIAL_INJECTED_AT_ORIGIN",
            payload={
                "secret_id": secret_id,
                "name": name,
                "bound_origin": bound_origin,
                "target_url": target_url,
                "actor_id": actor_id,
                "masked_reference": f"{{{{CREDENTIAL:{name}}}}}",
            },
        )

        return (plain_username, plain_secret)

    def export_secret(self, *args, **kwargs):
        """
        Rule 24 & Sub-Step 3D Invariant:
        Zero export API. Plaintext secrets can never be exported or retrieved.
        """
        raise SecretExportForbiddenError(
            "Plaintext secret export is strictly forbidden by system security invariant (Rule 24). "
            "Credentials can only be injected at runtime into a verified origin."
        )

    def revoke_credential(self, tenant_id: str, company_id: str, name: str, actor_id: str = "HUMAN_OWNER") -> bool:
        """Revokes a credential."""
        now = time.time()
        with db.get_connection() as conn:
            self.ensure_tables(conn)
            cursor = conn.execute(
                """
                UPDATE enterprise_secret_vault
                SET revoked_at = ?
                WHERE tenant_id = ? AND company_id = ? AND name = ? AND revoked_at IS NULL
                """,
                (now, tenant_id, company_id, name),
            )
            if hasattr(conn, "commit"):
                conn.commit()
            updated = cursor.rowcount > 0 if hasattr(cursor, "rowcount") else True

        if updated:
            evidence_service.record_event(
                tenant_id=tenant_id,
                company_id=company_id,
                event_type="CREDENTIAL_REVOKED",
                payload={"name": name, "actor_id": actor_id},
            )
        return updated
