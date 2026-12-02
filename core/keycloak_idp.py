"""
ZONATA UNIVERSAL AI COMPANY OPERATING SYSTEM
Keycloak Enterprise Identity & SSO Integration Engine
=====================================================
Integrates enterprise OpenID Connect (OIDC), SAML 2.0, and OAuth 2.0 authentication.
Translates enterprise identity assertions into ZONATA Identity Subjects.

Constitutional Invariants:
1. KEYCLOAK = WHO ARE YOU? (Identity / Authentication)
2. ZONATA AUTHORITY GATEWAY = WHAT ARE YOU PERMITTED TO DO? (Authorization / Policy)
3. Keycloak MUST NOT become the business-authority layer.
4. An authenticated identity possesses ZERO intrinsic business permissions without PolicyEngine clearance.
5. Immediate revocation: Offboarded identity instantly revokes active ZONATA authority leases.
"""

import os
import time
import json
import uuid
import base64
import hashlib
import hmac
import logging
import threading
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field, asdict

logger = logging.getLogger("zonata.auth.keycloak")

@dataclass
class KeycloakUserProfile:
    user_id: str
    username: str
    email: str
    first_name: str
    last_name: str
    realm: str
    tenant_id: str
    roles: List[str]
    groups: List[str]
    email_verified: bool = True
    enabled: bool = True
    session_id: Optional[str] = None
    authenticated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

@dataclass
class IdentityVerificationResult:
    authenticated: bool
    user_profile: Optional[KeycloakUserProfile] = None
    claims: Dict[str, Any] = field(default_factory=dict)
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "authenticated": self.authenticated,
            "user_profile": self.user_profile.to_dict() if self.user_profile else None,
            "claims": self.claims,
            "error_message": self.error_message
        }


class KeycloakIdPEngine:
    """
    Keycloak Enterprise Identity Provider Engine.
    Handles JWT validation, realm configurations, and identity federation.
    """
    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls) -> "KeycloakIdPEngine":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self, server_url: Optional[str] = None, realm: str = "zonata-enterprise"):
        self.server_url = server_url or os.environ.get("KEYCLOAK_URL", "http://localhost:8080/auth")
        self.realm = realm
        self._user_directory: Dict[str, KeycloakUserProfile] = {}
        self._revoked_sessions: set = set()
        self._outage_active = False
        self._lock = threading.Lock()
        self._seed_directory()

    def simulate_outage(self, enabled: bool):
        """Simulates Keycloak cluster outage for chaos injection."""
        self._outage_active = enabled
        logger.warning(f"KEYCLOAK SIMULATE OUTAGE: enabled={enabled}")

    def _seed_directory(self):
        """Seeds default enterprise user directory."""
        admin_user = KeycloakUserProfile(
            user_id="usr_admin_001",
            username="admin@zonata.io",
            email="admin@zonata.io",
            first_name="Global",
            last_name="Administrator",
            realm=self.realm,
            tenant_id="tnt_primary",
            roles=["realm-admin", "executive"],
            groups=["/C-Suite", "/Board"]
        )
        self._user_directory[admin_user.user_id] = admin_user

    def authenticate_token(self, token_string: str) -> IdentityVerificationResult:
        """
        Validates an OIDC bearer token.
        Extracts claims and checks against revocation list.
        """
        if self._outage_active:
            return IdentityVerificationResult(
                authenticated=False,
                error_message="Keycloak IdP service unavailable (Connection refused)"
            )

        try:
            import hashlib
            import hmac
            from core.auth import UserManager, SessionManager, TokenRevocationStore, get_auth_secret_key

            token_clean = token_string.strip()
            app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
            strict_mode = (
                app_env in ("staging", "production", "prod")
                or os.environ.get("ZONATA_STRICT_IDENTITY", "0") == "1"
                or os.environ.get("ZONATA_STRICT_AUTH", "0") == "1"
                or os.environ.get("ZONATA_PRODUCTION", "0") == "1"
            )

            # Primary authoritative verification via ZONATA identity authority when applicable
            primary_claims = UserManager.verify_token(token_clean)
            if primary_claims:
                claims = {
                    "sub": primary_claims["user_id"],
                    "tenant_id": primary_claims["tenant_id"],
                    "session_id": primary_claims.get("sid", primary_claims["token_id"]),
                    "roles": [primary_claims.get("role", "OPERATOR")],
                    "exp": primary_claims["exp"],
                }
            elif strict_mode:
                # In strict/staging/prod mode, require cryptographic HMAC-SHA256 JWT signature + exp
                parts = token_clean.split(".")
                if len(parts) != 3 or not parts[2]:
                    return IdentityVerificationResult(
                        authenticated=False,
                        error_message="Strict identity check failed: unsigned or malformed token rejected",
                    )
                kc_secret = (os.environ.get("KEYCLOAK_HMAC_SECRET") or "").encode("utf-8") or get_auth_secret_key()
                signing_input = f"{parts[0]}.{parts[1]}".encode("utf-8")
                expected_sig = base64.urlsafe_b64encode(
                    hmac.new(kc_secret, signing_input, hashlib.sha256).digest()
                ).decode("ascii").rstrip("=")
                if not hmac.compare_digest(parts[2].rstrip("="), expected_sig):
                    return IdentityVerificationResult(
                        authenticated=False,
                        error_message="Strict identity check failed: invalid token signature",
                    )
                payload_str = base64.urlsafe_b64decode(parts[1] + "==").decode("utf-8")
                claims = json.loads(payload_str)
                if "exp" not in claims:
                    return IdentityVerificationResult(
                        authenticated=False,
                        error_message="Strict identity check failed: token missing exp claim",
                    )
            elif token_clean.startswith("{") and token_clean.endswith("}"):
                claims = json.loads(token_clean)
            elif "." in token_clean:
                parts = token_clean.split(".")
                if len(parts) >= 2:
                    payload_str = base64.urlsafe_b64decode(parts[1] + "==").decode("utf-8")
                    claims = json.loads(payload_str)
                else:
                    claims = {"sub": token_clean}
            else:
                claims = {"sub": token_clean}

            if "exp" in claims and float(claims["exp"]) < time.time():
                return IdentityVerificationResult(
                    authenticated=False,
                    claims=claims,
                    error_message="Token has expired"
                )

            user_id = claims.get("sub", claims.get("user_id", "usr_unknown"))
            sess_id = claims.get("session_id", claims.get("sid", f"sess_{user_id}"))

            if sess_id in self._revoked_sessions or TokenRevocationStore.is_revoked(sess_id) or SessionManager.is_session_revoked(sess_id):
                return IdentityVerificationResult(
                    authenticated=False,
                    error_message=f"Session {sess_id} has been revoked"
                )

            # Check directory
            user = self._user_directory.get(user_id)
            if not user:
                # Provision JIT (Just-In-Time) identity profile
                user = KeycloakUserProfile(
                    user_id=user_id,
                    username=claims.get("preferred_username", claims.get("email", user_id)),
                    email=claims.get("email", f"{user_id}@enterprise.corp"),
                    first_name=claims.get("given_name", "Corporate"),
                    last_name=claims.get("family_name", "User"),
                    realm=self.realm,
                    tenant_id=claims.get("tenant_id", "tnt_primary"),
                    roles=claims.get("realm_access", {}).get("roles", claims.get("roles", ["employee"])),
                    groups=claims.get("groups", ["/Staff"]),
                    session_id=sess_id
                )
                with self._lock:
                    self._user_directory[user_id] = user

            if not user.enabled:
                return IdentityVerificationResult(
                    authenticated=False,
                    error_message="User account is disabled in Keycloak"
                )

            logger.info(f"KEYCLOAK AUTHENTICATION SUCCESS: User '{user.email}' [Realm: {self.realm}]")
            return IdentityVerificationResult(
                authenticated=True,
                user_profile=user,
                claims=claims
            )
        except Exception as e:
            logger.warning(f"KEYCLOAK AUTHENTICATION FAILED: {type(e).__name__}: {e}")
            return IdentityVerificationResult(
                authenticated=False,
                error_message="Identity token verification failed"
            )

    def revoke_session(self, session_id: str):
        """Revokes a session immediately across the unified ZONATA identity authority."""
        with self._lock:
            self._revoked_sessions.add(session_id)
        try:
            from core.auth import SessionManager, TokenRevocationStore
            TokenRevocationStore.revoke(session_id)
            SessionManager.revoke_session_by_id(session_id)
        except Exception:
            pass
        logger.warning(f"KEYCLOAK SESSION REVOKED: {session_id}")

    def offboard_user(self, user_id: str):
        """Offboards a user, disabling account and revoking all sessions."""
        with self._lock:
            user = self._user_directory.get(user_id)
            if user:
                user.enabled = False
                if user.session_id:
                    self._revoked_sessions.add(user.session_id)
                    try:
                        from core.auth import SessionManager, TokenRevocationStore
                        TokenRevocationStore.revoke(user.session_id)
                        SessionManager.revoke_session_by_id(user.session_id)
                    except Exception:
                        pass
                logger.warning(f"KEYCLOAK USER OFFBOARDED: {user_id}")

# Global singleton instance
keycloak_idp = KeycloakIdPEngine.get_instance()

