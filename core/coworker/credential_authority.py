"""
ZONATA Universal AI Co-worker Fabric — Credential Authority
Provides scoped, short-lived tokens, secret vault reference URI resolution,
credential revocation, and MFA pause/resume state handling.
Strict invariant: Never exposes raw owner credentials to an LLM context.
"""

from typing import Dict, List, Optional, Any, Tuple
import math
import time
import hashlib
import hmac
import secrets
from core.vault.vault import OriginBoundSecretVault, VaultNotConfiguredError

_MAX_TOKEN_TTL_SEC = 86400.0
_MFA_CHALLENGE_TTL_SEC = 300.0


class CredentialAuthority:
    """
    Sovereign Credential Authority.
    Mediates access to third-party services, desktop login sessions, and APIs.
    Uses canonical OriginBoundSecretVault (KMS_MASTER_KEY / AES-256-GCM) and
    strictly tenant-scopes all ephemeral tokens and MFA challenges.
    """

    def __init__(self, tenant_id: str):
        if not tenant_id or not str(tenant_id).strip():
            raise ValueError("tenant_id is mandatory for CredentialAuthority")
        self.tenant_id = str(tenant_id).strip()
        self._vault: Optional[OriginBoundSecretVault] = None
        self._vault_status: str = "UNINITIALIZED"
        self._active_tokens: Dict[str, Dict[str, Any]] = {}
        self._mfa_challenges: Dict[str, Dict[str, Any]] = {}
        self._mfa_hmac_key: bytes = secrets.token_bytes(32)

    def get_vault(self) -> Optional[OriginBoundSecretVault]:
        """Lazily resolve canonical OriginBoundSecretVault; returns None (NOT_CONFIGURED) if KMS key unset."""
        if self._vault is not None:
            return self._vault
        try:
            self._vault = OriginBoundSecretVault()
            self._vault_status = "CONFIGURED"
        except VaultNotConfiguredError:
            self._vault = None
            self._vault_status = "NOT_CONFIGURED"
        return self._vault

    def issue_scoped_token(
        self,
        worker_id: str,
        service: str,
        scope: List[str],
        ttl_seconds: float = 300,
    ) -> str:
        """Issues a short-lived tenant-scoped token for a worker."""
        try:
            ttl = float(ttl_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("ttl_seconds must be a finite positive number") from exc
        if not math.isfinite(ttl) or ttl <= 0 or ttl > _MAX_TOKEN_TTL_SEC:
            raise ValueError(f"ttl_seconds must be finite and in (0, {_MAX_TOKEN_TTL_SEC}]")
        token_id = f"tok_{secrets.token_hex(12)}"
        now = time.time()
        self._active_tokens[token_id] = {
            "tenant_id": self.tenant_id,
            "worker_id": worker_id,
            "service": service,
            "scope": list(scope or []),
            "issued_at": now,
            "expires_at": now + ttl,
            "status": "ACTIVE",
        }
        return token_id

    def validate_token(self, token_id: str, required_scope: str) -> Tuple[bool, Optional[str]]:
        """Validates that a scoped token belongs to this tenant, is active, and not expired."""
        record = self._active_tokens.get(token_id)
        if not record or record.get("tenant_id") != self.tenant_id:
            return False, "Token not found"
        if record["status"] != "ACTIVE":
            return False, f"Token is {record['status']}"
        if not math.isfinite(record["expires_at"]) or time.time() > record["expires_at"]:
            record["status"] = "EXPIRED"
            return False, "Token has expired"
        if required_scope not in record["scope"] and "*" not in record["scope"]:
            return False, f"Scope '{required_scope}' not granted"
        return True, None

    def revoke_token(self, token_id: str, reason: str = "Manual revocation") -> bool:
        record = self._active_tokens.get(token_id)
        if not record or record.get("tenant_id") != self.tenant_id:
            return False
        record["status"] = "REVOKED"
        record["revocation_reason"] = reason
        return True

    def request_mfa_authentication(
        self, mission_id: str, service: str, prompt: str, ttl_seconds: float = _MFA_CHALLENGE_TTL_SEC
    ) -> str:
        """Pauses execution in AUTH_REQUIRED state awaiting human MFA completion."""
        ttl = float(ttl_seconds) if math.isfinite(float(ttl_seconds)) and 0 < float(ttl_seconds) <= 3600 else _MFA_CHALLENGE_TTL_SEC
        now = time.time()
        challenge_id = f"mfa_{secrets.token_hex(8)}"
        self._mfa_challenges[challenge_id] = {
            "tenant_id": self.tenant_id,
            "mission_id": mission_id,
            "service": service,
            "prompt": prompt,
            "status": "PENDING",
            "created_at": now,
            "expires_at": now + ttl,
        }
        return challenge_id

    def fulfill_mfa_challenge(self, challenge_id: str, confirmation_token: str) -> bool:
        """Human submits MFA confirmation to resume paused Mission (tenant-scoped, expiry-checked)."""
        if not confirmation_token or not str(confirmation_token).strip():
            return False
        challenge = self._mfa_challenges.get(challenge_id)
        if not challenge or challenge.get("tenant_id") != self.tenant_id:
            return False
        if challenge["status"] != "PENDING":
            return False
        now = time.time()
        exp = challenge.get("expires_at")
        if exp is None or now > float(exp):
            challenge["status"] = "EXPIRED"
            return False
        challenge["status"] = "FULFILLED"
        challenge["fulfilled_at"] = now
        challenge["token_mac"] = hmac.new(
            self._mfa_hmac_key, str(confirmation_token).encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return True

    def get_challenge_status(self, challenge_id: str) -> Optional[str]:
        challenge = self._mfa_challenges.get(challenge_id)
        if not challenge or challenge.get("tenant_id") != self.tenant_id:
            return None
        return challenge.get("status")
