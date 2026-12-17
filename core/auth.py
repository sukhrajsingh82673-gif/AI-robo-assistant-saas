"""
RoboAssistant Company OS 1.0 — Multi-Tenant IAM, Cryptographic Tokens & Scoped RBAC
Production Hardened: Enforces 'UNAUTHENTICATED REQUEST != TENANT IDENTITY'.
Strict cryptographic verification, anti-spoofing tenant isolation, and granular RBAC.
"""

import hmac
import hashlib
import base64
import secrets
import smtplib
import ssl
import struct
import time
import uuid
import json
import os
import threading
import random
import unicodedata
from collections import deque
from email.message import EmailMessage
from typing import Optional, Dict, Any, List, Set, Tuple
from .db import db, tenant_scope as db_tenant_scope

def get_auth_secret_key() -> bytes:
    """
    Resolves the sovereign HMAC signing key with strict production safety:
    1. Checks environment variable ZONATA_AUTH_SECRET
    2. Checks SecretManager for managed vault key
    3. In production mode (APP_ENV=production or ZONATA_STRICT_AUTH=1), refuses hardcoded default and raises RuntimeError.
    4. In development mode, falls back to internal dev secret.
    """
    from .secrets import SecretManager
    secret = (
        os.environ.get("ZONATA_AUTH_SECRET")
        or os.environ.get("JWT_SECRET")
        or os.environ.get("SESSION_SECRET")
    )
    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
    is_strict = (app_env in ("production", "prod", "staging")) or (os.environ.get("ZONATA_STRICT_AUTH", "0") == "1") or (os.environ.get("ZONATA_REQUIRE_EXPLICIT_SECRET", "0") == "1")
    if secret:
        if is_strict and len(secret.strip()) < 32:
            raise RuntimeError("Production Sovereign Security Violation: ZONATA_AUTH_SECRET must be at least 32 characters with high entropy in production mode.")
        return secret.encode("utf-8")
    managed_key = SecretManager.get_secret("sec_sovereign_auth_key")
    if managed_key:
        return managed_key.encode("utf-8")
    if is_strict:
        raise RuntimeError("Production Sovereign Security Violation: ZONATA_AUTH_SECRET environment variable is required in production mode. Hardcoded fallback prohibited.")
    return b"ROBOASSISTANT_INTERNAL_TENANT_HMAC_SECRET_2026"

def compute_key_fingerprint(key: bytes) -> str:
    """
    Computes a deterministic, non-reversible SHA-256 cryptographic fingerprint of a signing key.
    Enables safe revocation auditing and key tracking without ever exposing raw secret material in logs or revocation lists.
    """
    if isinstance(key, str):
        key = key.encode("utf-8")
    return hashlib.sha256(key).hexdigest()

def get_verification_keys() -> List[bytes]:
    """
    Returns the primary signing key and any active previous rotated keys to support zero-downtime key rotation.
    Enforces expiration window and emergency key fingerprint revocation list.
    """
    primary = get_auth_secret_key()
    keys = [primary]

    # Collect revoked key fingerprints (never raw secrets)
    revoked_fps = set()
    for env_var in ("ZONATA_REVOKED_KEY_FINGERPRINTS", "ZONATA_REVOKED_AUTH_SECRETS"):
        val = os.environ.get(env_var, "")
        for item in val.split(","):
            item = item.strip()
            if item:
                revoked_fps.add(item)
                # If an operator passed a raw secret string, fingerprint it so it matches safely
                revoked_fps.add(compute_key_fingerprint(item.encode("utf-8")))

    # Check rotation window expiry for previous key
    now = time.time()
    rotation_expires_at = None
    exp_str = os.environ.get("ZONATA_PREVIOUS_AUTH_SECRET_EXPIRES_AT")
    if exp_str:
        try:
            rotation_expires_at = float(exp_str)
        except ValueError:
            rotation_expires_at = None

    is_window_valid = (rotation_expires_at is None) or (now <= rotation_expires_at)

    if is_window_valid and (os.environ.get("ZONATA_EMERGENCY_RETIRE_PREVIOUS_KEY", "0") != "1"):
        prev_secret = os.environ.get("ZONATA_PREVIOUS_AUTH_SECRET")
        if prev_secret:
            prev_bytes = prev_secret.encode("utf-8")
            prev_fp = compute_key_fingerprint(prev_bytes)
            if prev_fp not in revoked_fps and prev_bytes != primary:
                keys.append(prev_bytes)
        from .secrets import SecretManager
        prev_managed = SecretManager.get_secret("sec_sovereign_previous_auth_key")
        if prev_managed:
            prev_m_bytes = prev_managed.encode("utf-8")
            prev_m_fp = compute_key_fingerprint(prev_m_bytes)
            if prev_m_fp not in revoked_fps and prev_m_bytes != primary and prev_m_bytes not in keys:
                keys.append(prev_m_bytes)
    return keys

def emergency_retire_previous_secret(secret_or_fingerprint: Optional[str] = None):
    """
    Emergency procedure: Immediately retires and revokes previous signing secret,
    causing all sessions signed with that key to fail verification immediately across all nodes.
    Stores the cryptographic fingerprint rather than raw secret material.
    """
    os.environ["ZONATA_EMERGENCY_RETIRE_PREVIOUS_KEY"] = "1"
    if secret_or_fingerprint:
        # Determine fingerprint
        fp = secret_or_fingerprint
        if len(secret_or_fingerprint) != 64 or not all(c in "0123456789abcdefABCDEF" for c in secret_or_fingerprint):
            fp = compute_key_fingerprint(secret_or_fingerprint.encode("utf-8"))
        existing = os.environ.get("ZONATA_REVOKED_KEY_FINGERPRINTS", "")
        updated = f"{existing},{fp}".strip(",")
        os.environ["ZONATA_REVOKED_KEY_FINGERPRINTS"] = updated
        # Also maintain ZONATA_REVOKED_AUTH_SECRETS with fingerprint for backward compatibility
        existing_rev = os.environ.get("ZONATA_REVOKED_AUTH_SECRETS", "")
        os.environ["ZONATA_REVOKED_AUTH_SECRETS"] = f"{existing_rev},{fp}".strip(",")
    os.environ.pop("ZONATA_PREVIOUS_AUTH_SECRET", None)

def generate_secure_auth_secret(num_bytes: int = 32) -> str:
    """
    Generates a cryptographically secure random authentication secret using CSPRNG.
    Default 32 bytes yields 256 bits of true cryptographic entropy.
    """
    import secrets
    return secrets.token_hex(num_bytes)

def __getattr__(name: str):
    if name == "SECRET_KEY":
        return get_auth_secret_key()
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")

class UserRole:
    OWNER = "OWNER"
    EXECUTIVE = "EXECUTIVE"
    MANAGER = "MANAGER"
    OPERATOR = "OPERATOR"
    OBSERVER = "OBSERVER"
    AUDITOR = "AUDITOR"
    SYSTEM_AGENT = "SYSTEM_AGENT"
    GLOBAL_ADMIN = "GLOBAL_ADMIN"

class AuthExceptions:
    class AuthenticationError(Exception):
        """Raised when a request lacks valid authentication."""
        pass

    class TenantIsolationViolation(Exception):
        """Raised when an identity attempts to access cross-tenant resources."""
        pass

    class AuthorizationError(Exception):
        """Raised when an authenticated identity lacks sufficient role or permission."""
        pass

class TokenRevocationStore:
    _revoked_token_ids: Set[str] = set()

    @classmethod
    def revoke(cls, token_id: str):
        cls._revoked_token_ids.add(token_id)
        try:
            with db.get_connection() as conn:
                conn.execute(
                    "INSERT INTO auth_revoked_tokens (token_id, revoked_at) VALUES (?, ?) ON CONFLICT (token_id) DO UPDATE SET revoked_at = EXCLUDED.revoked_at",
                    (token_id, time.time())
                )
                conn.commit()
        except Exception:
            pass  # In-memory revocation remains active even if table not yet migrated

    @classmethod
    def is_revoked(cls, token_id: str) -> bool:
        if token_id in cls._revoked_token_ids:
            return True
        try:
            with db.get_connection() as conn:
                row = conn.execute("SELECT token_id FROM auth_revoked_tokens WHERE token_id = ?", (token_id,)).fetchone()
                if row:
                    cls._revoked_token_ids.add(token_id)
                    return True
        except Exception:
            pass
        return False

    @classmethod
    def record_token_owner(
        cls,
        token_id: str,
        user_id: str,
        tenant_id: str,
        session_id: Optional[str],
        expires_at: float,
    ) -> None:
        try:
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO auth_token_owners (token_id, user_id, tenant_id, session_id, created_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (token_id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        tenant_id = EXCLUDED.tenant_id,
                        session_id = EXCLUDED.session_id
                    """,
                    (token_id, user_id, tenant_id, session_id, time.time(), expires_at),
                )
                conn.commit()
        except Exception:
            pass

    @classmethod
    def revoke_with_ownership(
        cls,
        token_or_id: str,
        actor_ctx: Dict[str, Any],
    ) -> Tuple[bool, int, Dict[str, Any]]:
        """
        F11: Enforce strict ownership/tenant checks before revoking a token.
        Users may revoke only their own tokens; tenant OWNER/GLOBAL_ADMIN may revoke
        tokens belonging strictly to their own tenant (GLOBAL_ADMIN across tenants).
        """
        if not token_or_id:
            return False, 400, {"error": "Missing token or token_id to revoke"}

        tok_id = token_or_id
        token_claims: Optional[Dict[str, Any]] = None
        if "." in token_or_id:
            verified = UserManager.verify_token(token_or_id)
            if verified:
                token_claims = verified
                tok_id = str(verified.get("token_id") or "")
            else:
                try:
                    p_str, sig = token_or_id.rsplit(".", 1)
                    sig_ok = False
                    for k in get_verification_keys():
                        expected = hmac.new(k, p_str.encode("utf-8"), hashlib.sha256).hexdigest()
                        if hmac.compare_digest(sig, expected):
                            sig_ok = True
                            break
                    if sig_ok:
                        parsed = json.loads(p_str)
                        if isinstance(parsed, dict) and parsed.get("token_id"):
                            tok_id = str(parsed["token_id"])
                            token_claims = parsed
                except Exception:
                    tok_id = token_or_id

        owner_user_id: Optional[str] = None
        owner_tenant_id: Optional[str] = None
        linked_session_id: Optional[str] = None

        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT user_id, tenant_id, session_id FROM auth_token_owners WHERE token_id = ?",
                    (tok_id,),
                ).fetchone()
                if row:
                    r = dict(row)
                    owner_user_id = r["user_id"]
                    owner_tenant_id = r["tenant_id"]
                    linked_session_id = r.get("session_id")
                else:
                    srow = conn.execute(
                        "SELECT session_id, user_id, tenant_id FROM auth_sessions WHERE session_id = ? OR current_token_id = ?",
                        (tok_id, tok_id),
                    ).fetchone()
                    if srow:
                        sr = dict(srow)
                        owner_user_id = sr["user_id"]
                        owner_tenant_id = sr["tenant_id"]
                        linked_session_id = sr["session_id"]
        except Exception:
            pass

        if not owner_user_id and token_claims:
            owner_user_id = token_claims.get("user_id")
            owner_tenant_id = token_claims.get("tenant_id")
            linked_session_id = token_claims.get("sid")

        actor_uid = str(actor_ctx.get("user_id") or "")
        actor_tid = str(actor_ctx.get("tenant_id") or "")
        actor_role = str(actor_ctx.get("role") or "")
        actor_tok_id = str(actor_ctx.get("token_id") or "")

        if not owner_user_id or not owner_tenant_id:
            if tok_id == actor_tok_id and actor_tok_id:
                owner_user_id = actor_uid
                owner_tenant_id = actor_tid
            else:
                return False, 404, {"error": "Token not found or ownership unverifiable"}

        if actor_role != UserRole.GLOBAL_ADMIN and owner_tenant_id != actor_tid:
            return False, 403, {"error": "Forbidden", "detail": "Cross-tenant token revocation is prohibited."}

        if owner_user_id != actor_uid and actor_role not in (UserRole.OWNER, UserRole.GLOBAL_ADMIN):
            return False, 403, {"error": "Forbidden", "detail": "Users can revoke only their own sessions or tokens."}

        cls.revoke(tok_id)
        if linked_session_id:
            SessionManager.revoke_session_by_id(linked_session_id)
        return True, 200, {"success": True, "revoked_token_id": tok_id, "session_id": linked_session_id}

class TenantManager:
    @staticmethod
    def create_tenant(name: str, plan: str = "ENTERPRISE") -> Dict[str, Any]:
        tenant_id = f"tnt_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO tenants (tenant_id, name, plan, status, created_at) VALUES (?, ?, ?, ?, ?)",
                (tenant_id, name, plan, "ACTIVE", now)
            )
            conn.commit()
        return {"tenant_id": tenant_id, "name": name, "plan": plan, "status": "ACTIVE"}

    @staticmethod
    def get_tenant(tenant_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute("SELECT * FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
            if row:
                return dict(row)
        return None

    @staticmethod
    def list_tenants() -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            rows = conn.execute("SELECT * FROM tenants ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

class RateLimiter:
    """Sliding-window rate limiter for sensitive authentication endpoints supporting distributed instances."""
    _records: Dict[str, List[float]] = {}
    _lock = threading.Lock()

    @classmethod
    def is_allowed(cls, key: str, max_requests: int = 5, window_seconds: float = 60.0) -> Tuple[bool, int]:
        now = time.time()
        # Attempt database-backed distributed sliding window across cluster instances with write-lock serialization
        try:
            with db.get_connection() as conn:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                except Exception:
                    pass  # Postgres or connection wrapper manages transactions via __enter__

                # 1. Scoped pruning for THIS rate_key only using idx_auth_rate_limits_key (rate_key, attempt_timestamp)
                conn.execute(
                    "DELETE FROM auth_rate_limits WHERE rate_key = ? AND attempt_timestamp < ?",
                    (key, now - window_seconds)
                )
                rows = conn.execute(
                    "SELECT attempt_timestamp FROM auth_rate_limits WHERE rate_key = ? AND attempt_timestamp >= ? ORDER BY attempt_timestamp ASC",
                    (key, now - window_seconds)
                ).fetchall()
                if len(rows) >= max_requests:
                    oldest = rows[0][0] if isinstance(rows[0], (tuple, list)) else rows[0]["attempt_timestamp"]
                    retry_after = int(window_seconds - (now - oldest)) + 1
                    conn.commit()
                    return False, max(1, retry_after)
                conn.execute(
                    "INSERT INTO auth_rate_limits (rate_key, attempt_timestamp) VALUES (?, ?)",
                    (key, now)
                )
                # 2. Probabilistic background cleanup (1 in 100 requests) to purge abandoned keys without table contention
                if random.random() < 0.01:
                    conn.execute(
                        "DELETE FROM auth_rate_limits WHERE attempt_timestamp < ?",
                        (now - 3600.0,)
                    )
                conn.commit()
                return True, 0
        except Exception:
            # Fallback to local in-memory sliding window if rate_limits table not migrated or DB unreachable
            pass

        with cls._lock:
            timestamps = cls._records.get(key, [])
            valid_timestamps = [t for t in timestamps if now - t < window_seconds]
            if len(valid_timestamps) >= max_requests:
                cls._records[key] = valid_timestamps
                retry_after = int(window_seconds - (now - valid_timestamps[0])) + 1
                return False, max(1, retry_after)
            valid_timestamps.append(now)
            cls._records[key] = valid_timestamps
            return True, 0

    @classmethod
    def rate_limit_ip_and_account(
        cls,
        ip: str,
        account: Optional[str] = None,
        max_ip_requests: int = 20,
        max_account_requests: int = 5,
        window_seconds: float = 60.0
    ) -> Tuple[bool, int, str]:
        """
        Dual-axis rate limiting evaluating both source IP address and account identifier.
        Returns: (is_allowed: bool, retry_after: int, violation_axis: str)
        """
        ip_key = f"ip:{ip}"
        ip_ok, ip_retry = cls.is_allowed(ip_key, max_requests=max_ip_requests, window_seconds=window_seconds)
        if not ip_ok:
            return False, ip_retry, "IP_RATE_LIMIT_EXCEEDED"
        if account:
            acc_key = f"account:{account.strip().lower()}"
            acc_ok, acc_retry = cls.is_allowed(acc_key, max_requests=max_account_requests, window_seconds=window_seconds)
            if not acc_ok:
                return False, acc_retry, "ACCOUNT_RATE_LIMIT_EXCEEDED"
        return True, 0, ""


DEFAULT_PBKDF2_ITERATIONS = int(os.environ.get("ZONATA_PBKDF2_ITERATIONS") or os.environ.get("PBKDF2_ITERATIONS") or "600000")
if DEFAULT_PBKDF2_ITERATIONS < 10000:
    DEFAULT_PBKDF2_ITERATIONS = 10000
elif DEFAULT_PBKDF2_ITERATIONS > 2000000:
    DEFAULT_PBKDF2_ITERATIONS = 2000000

MAX_PASSWORD_BYTES = 4096

def evaluate_secret_entropy(secret: str) -> Dict[str, Any]:
    """
    Evaluates Shannon entropy and character distribution of a signing secret.
    Distinguishes raw secret length from true cryptographic entropy.
    """
    import math
    from collections import Counter
    if not secret:
        return {"length": 0, "entropy_bits_per_char": 0.0, "total_entropy_bits": 0.0, "unique_chars": 0, "is_high_entropy": False}
    counts = Counter(secret)
    total = len(secret)
    entropy_per_char = -sum((c / total) * math.log2(c / total) for c in counts.values())
    total_entropy = entropy_per_char * total
    unique_chars = len(counts)
    is_high_entropy = (total >= 32) and (entropy_per_char >= 3.0) and (unique_chars >= 10)
    return {
        "length": total,
        "entropy_bits_per_char": round(entropy_per_char, 3),
        "total_entropy_bits": round(total_entropy, 1),
        "unique_chars": unique_chars,
        "is_high_entropy": is_high_entropy
    }


def hash_password(password: str, salt: Optional[str] = None, iterations: Optional[int] = None) -> Tuple[str, str]:
    """
    Computes PBKDF2-HMAC-SHA256 hash with unique cryptographic salt.
    Enforces Unicode NFC normalization and 4096-byte input ceiling to prevent algorithmic DoS.
    Encodes iterations metadata in prefix to support future algorithm and parameter upgrades.
    """
    import secrets
    if not isinstance(password, str):
        raise TypeError("Password must be a string")
    norm_password = unicodedata.normalize("NFC", password)
    pw_bytes = norm_password.encode("utf-8")
    if len(pw_bytes) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password exceeds maximum supported length ({MAX_PASSWORD_BYTES} bytes)")

    if iterations is None:
        iterations = int(os.environ.get("ZONATA_PBKDF2_ITERATIONS") or os.environ.get("PBKDF2_ITERATIONS") or DEFAULT_PBKDF2_ITERATIONS)
    if iterations < 10000 or iterations > 2000000:
        iterations = DEFAULT_PBKDF2_ITERATIONS
    if not salt:
        salt = secrets.token_hex(16)
    raw_hash = hashlib.pbkdf2_hmac("sha256", pw_bytes, salt.encode("utf-8"), iterations).hex()
    formatted = f"pbkdf2_sha256${iterations}${salt}${raw_hash}"
    return formatted, salt


def verify_password_with_upgrade(password: str, salt: str, expected_hash: str) -> Tuple[bool, bool]:
    """
    Constant-time verification of supplied password against PBKDF2 digest.
    Returns: (is_valid: bool, needs_upgrade: bool)
    Safely rejects malformed encodings without throwing unhandled exceptions.
    Guarantees needs_upgrade is strictly False whenever is_valid is False.
    """
    if not expected_hash or not isinstance(expected_hash, str) or not isinstance(password, str):
        return False, False
    norm_password = unicodedata.normalize("NFC", password)
    pw_bytes = norm_password.encode("utf-8")
    if len(pw_bytes) > MAX_PASSWORD_BYTES:
        return False, False

    current_default_iter = int(os.environ.get("ZONATA_PBKDF2_ITERATIONS") or os.environ.get("PBKDF2_ITERATIONS") or DEFAULT_PBKDF2_ITERATIONS)
    if current_default_iter < 10000 or current_default_iter > 2000000:
        current_default_iter = DEFAULT_PBKDF2_ITERATIONS

    if expected_hash.startswith("pbkdf2_sha256$"):
        parts = expected_hash.split("$")
        if len(parts) == 4:
            _, iter_str, stored_salt, stored_hash = parts
            try:
                iterations = int(iter_str)
                if iterations <= 0 or iterations > 2000000 or not stored_salt or not stored_hash:
                    return False, False
                computed = hashlib.pbkdf2_hmac("sha256", pw_bytes, stored_salt.encode("utf-8"), iterations).hex()
                is_valid = hmac.compare_digest(computed, stored_hash)
                needs_upgrade = is_valid and (iterations < current_default_iter)
                return is_valid, needs_upgrade
            except Exception:
                return False, False
        return False, False

    # Backward compatibility with unformatted raw hex hashes
    for check_iter in [current_default_iter, 100000]:
        try:
            computed = hashlib.pbkdf2_hmac("sha256", pw_bytes, salt.encode("utf-8"), check_iter).hex()
            if hmac.compare_digest(computed, expected_hash):
                return True, True
        except Exception:
            pass
    return False, False


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    """Constant-time verification of supplied password against PBKDF2 digest."""
    is_valid, _ = verify_password_with_upgrade(password, salt, expected_hash)
    return is_valid


def normalize_email(email: Optional[str]) -> str:
    """Canonicalize email for identity uniqueness (case + Gmail/Googlemail aliases)."""
    clean = str(email or "").strip().lower()
    if "@" not in clean:
        return clean
    local, domain = clean.rsplit("@", 1)
    if domain in ("gmail.com", "googlemail.com"):
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


class DuplicateNormalizedEmailError(ValueError):
    """Raised when a normalized email already maps to an active user."""


def _ensure_normalized_email_table(conn) -> None:
    if db.is_postgresql():
        return
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_normalized_emails (
                normalized_email TEXT PRIMARY KEY,
                user_id TEXT NOT NULL UNIQUE,
                tenant_id TEXT NOT NULL,
                raw_email TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
    except Exception:
        pass


class UserManager:
    @staticmethod
    def find_active_by_normalized_email(email: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        norm = normalize_email(email)
        if not norm:
            return None
        with db.get_connection() as conn:
            _ensure_normalized_email_table(conn)
            sql = (
                "SELECT u.* FROM users u "
                "LEFT JOIN user_normalized_emails une ON une.user_id = u.user_id "
                "WHERE u.status = 'ACTIVE' AND (lower(u.email) = ? OR une.normalized_email = ?)"
            )
            params: List[Any] = [str(email or "").strip().lower(), norm]
            if tenant_id:
                sql += " AND u.tenant_id = ?"
                params.append(tenant_id)
            row = conn.execute(sql, tuple(params)).fetchone()
            if row:
                return dict(row)
            # Legacy fallback when user existed before user_normalized_emails tracking
            q = "SELECT * FROM users WHERE status = 'ACTIVE'"
            q_params: List[Any] = []
            if tenant_id:
                q += " AND tenant_id = ?"
                q_params.append(tenant_id)
            for candidate in conn.execute(q, tuple(q_params)).fetchall():
                c_dict = dict(candidate)
                if normalize_email(c_dict.get("email")) == norm:
                    return c_dict
        return None

    @staticmethod
    def create_user(tenant_id: str, email: str, name: str, role: str = UserRole.OWNER, company_id: Optional[str] = None) -> Dict[str, Any]:
        user_id = f"usr_{uuid.uuid4().hex[:8]}"
        now = time.time()
        norm = normalize_email(email)
        with db_tenant_scope(tenant_id):
            with db.get_connection() as conn:
                _ensure_normalized_email_table(conn)
                try:
                    conn.execute(
                        "INSERT INTO user_normalized_emails (normalized_email, user_id, tenant_id, raw_email, created_at) VALUES (?, ?, ?, ?, ?)",
                        (norm, user_id, tenant_id, email, now),
                    )
                    conn.execute(
                        "INSERT INTO users (user_id, tenant_id, email, name, role, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (user_id, tenant_id, email, name, role, "ACTIVE", now)
                    )
                    conn.commit()
                except Exception as exc:
                    conn.rollback()
                    msg = str(exc).lower()
                    if "unique" in msg or "duplicate" in msg or "constraint" in msg:
                        raise DuplicateNormalizedEmailError("An active account with this email already exists") from exc
                    raise
        return {
            "user_id": user_id,
            "tenant_id": tenant_id,
            "company_id": company_id or "comp_primary",
            "email": email,
            "normalized_email": norm,
            "name": name,
            "role": role
        }

    @staticmethod
    def create_user_with_credentials(
        tenant_id: str,
        email: str,
        name: str,
        password: str,
        role: str = UserRole.OWNER,
        company_id: Optional[str] = None,
        principal_type: str = "HUMAN",
        email_verified: int = 0,
        require_verified_email: int = 0,
    ) -> Dict[str, Any]:
        user_id = f"usr_{uuid.uuid4().hex[:8]}"
        now = time.time()
        norm = normalize_email(email)
        pw_hash, salt = hash_password(password)
        verified_at = now if email_verified else None
        with db_tenant_scope(tenant_id):
            with db.get_connection() as conn:
                _ensure_normalized_email_table(conn)
                try:
                    try:
                        conn.execute(
                            """
                            INSERT INTO users (
                                user_id, tenant_id, email, name, role, status, created_at,
                                email_verified, email_verified_at, principal_type, require_verified_email
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                user_id, tenant_id, email, name, role, "ACTIVE", now,
                                int(bool(email_verified)), verified_at, principal_type, int(bool(require_verified_email)),
                            ),
                        )
                    except Exception:
                        conn.execute(
                            "INSERT INTO users (user_id, tenant_id, email, name, role, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (user_id, tenant_id, email, name, role, "ACTIVE", now)
                        )
                    conn.execute(
                        "INSERT INTO user_normalized_emails (normalized_email, user_id, tenant_id, raw_email, created_at) VALUES (?, ?, ?, ?, ?)",
                        (norm, user_id, tenant_id, email, now),
                    )
                    conn.execute(
                        "INSERT INTO auth_credentials (user_id, password_hash, salt, failed_attempts, locked_until, created_at, updated_at) VALUES (?, ?, ?, 0, 0, ?, ?)",
                        (user_id, pw_hash, salt, now, now)
                    )
                    conn.commit()
                except Exception as exc:
                    conn.rollback()
                    msg = str(exc).lower()
                    if "unique" in msg or "duplicate" in msg or "constraint" in msg:
                        raise DuplicateNormalizedEmailError("An active account with this email already exists") from exc
                    raise
        return {
            "user_id": user_id,
            "tenant_id": tenant_id,
            "company_id": company_id or "comp_primary",
            "email": email,
            "normalized_email": norm,
            "name": name,
            "role": role,
            "principal_type": principal_type,
            "email_verified": bool(email_verified),
        }

    @staticmethod
    def authenticate_user(
        email: str,
        password: str,
        tenant_id: Optional[str] = None
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        now = time.time()
        user_dict = UserManager.find_active_by_normalized_email(email, tenant_id=tenant_id)
        if not user_dict:
            return False, None, "Invalid email or password"
        with db.get_connection() as conn:
            uid = user_dict["user_id"]

            if str(user_dict.get("principal_type") or "HUMAN").upper() in ("AI_EMPLOYEE", "AGENT", "SYSTEM_AGENT"):
                return False, None, "AI employees cannot sign in interactively."

            cred_row = conn.execute(
                "SELECT * FROM auth_credentials WHERE user_id = ?",
                (uid,)
            ).fetchone()

            if not cred_row:
                return False, None, "Credentials not enrolled for this account"

            cred = dict(cred_row)
            if cred.get("locked_until", 0) > now:
                remaining = int(cred["locked_until"] - now)
                return False, None, f"Account temporarily locked due to failed attempts. Try again in {remaining}s."

            is_valid, needs_upgrade = verify_password_with_upgrade(password, cred["salt"], cred["password_hash"])
            if is_valid:
                require_verified = bool(user_dict.get("require_verified_email")) or (
                    os.environ.get("ZONATA_REQUIRE_VERIFIED_EMAIL", "0") == "1"
                )
                if require_verified and not bool(user_dict.get("email_verified")):
                    return False, None, "EMAIL_NOT_VERIFIED: Verify your email before signing in."

                if needs_upgrade:
                    new_hash, new_salt = hash_password(password)
                    conn.execute(
                        "UPDATE auth_credentials SET password_hash = ?, salt = ?, failed_attempts = 0, locked_until = 0, updated_at = ? WHERE user_id = ? AND password_hash = ?",
                        (new_hash, new_salt, now, uid, cred["password_hash"])
                    )
                else:
                    conn.execute(
                        "UPDATE auth_credentials SET failed_attempts = 0, locked_until = 0, updated_at = ? WHERE user_id = ?",
                        (now, uid)
                    )
                conn.commit()
                return True, user_dict, "OK"
            else:
                fails = cred.get("failed_attempts", 0) + 1
                max_attempts = 5
                try:
                    from core.settings.service import settings_v2_service
                    cfg_attempts = settings_v2_service.resolve_runtime_value(
                        "sec_max_login_attempts",
                        tenant_id=user.get("tenant_id") or "tnt_primary",
                        company_id=user.get("company_id") or "comp_primary",
                        default=5,
                        fail_closed=False,
                    )
                    max_attempts = max(1, int(cfg_attempts or 5))
                except Exception:
                    max_attempts = 5
                locked_until = now + 600 if fails >= max_attempts else 0
                conn.execute(
                    "UPDATE auth_credentials SET failed_attempts = ?, locked_until = ?, updated_at = ? WHERE user_id = ?",
                    (fails, locked_until, now, uid)
                )
                conn.commit()
                return False, None, "Invalid email or password"

    @staticmethod
    def get_user(user_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if row:
                return dict(row)
        return None

    @staticmethod
    def generate_token(
        user: Dict[str, Any],
        expires_in_seconds: int = 86400 * 7,
        session_id: Optional[str] = None,
        purpose: str = "session",
    ) -> str:
        token_id = f"tok_{uuid.uuid4().hex[:12]}"
        now = time.time()
        uid = user.get("user_id", f"usr_{uuid.uuid4().hex[:6]}")
        tid = user["tenant_id"]
        sid = session_id or user.get("sid")
        exp = now + expires_in_seconds
        p_type = str(user.get("principal_type") or user.get("actor_type") or "HUMAN").strip()
        payload = {
            "token_id": token_id,
            "user_id": uid,
            "tenant_id": tid,
            "company_id": user.get("company_id", "comp_primary"),
            "role": user.get("role", UserRole.OPERATOR),
            "permissions": user.get("permissions", []),
            "principal_type": p_type,
            "actor_type": str(user.get("actor_type") or p_type).strip().lower(),
            "purpose": purpose,
            "iat": now,
            "exp": exp,
        }
        if sid:
            payload["sid"] = sid
        payload_str = json.dumps(payload, sort_keys=True)
        key = get_auth_secret_key()
        sig = hmac.new(key, payload_str.encode("utf-8"), hashlib.sha256).hexdigest()
        TokenRevocationStore.record_token_owner(token_id, uid, tid, sid, exp)
        return f"{payload_str}.{sig}"

    @staticmethod
    def verify_token(token: str, expected_purpose: str = "session") -> Optional[Dict[str, Any]]:
        try:
            parts = token.rsplit(".", 1)
            if len(parts) != 2:
                return None
            payload_str, sig = parts
            v_keys = get_verification_keys()
            valid = False
            for k in v_keys:
                expected_sig = hmac.new(k, payload_str.encode("utf-8"), hashlib.sha256).hexdigest()
                if hmac.compare_digest(sig, expected_sig):
                    valid = True
                    break
            if not valid:
                return None
            payload = json.loads(payload_str)

            if payload.get("purpose", "session") != expected_purpose:
                return None

            if payload.get("exp", 0) < time.time():
                return None

            if TokenRevocationStore.is_revoked(payload.get("token_id", "")):
                return None

            sid = payload.get("sid")
            if sid:
                if not SessionManager.is_session_active(sid):
                    return None

            return payload
        except Exception:
            return None

    @staticmethod
    def create_session_token(tenant_id: str, user_id: str = "admin", role: str = UserRole.OWNER, company_id: str = "comp_primary") -> str:
        user = {
            "user_id": user_id,
            "tenant_id": tenant_id,
            "company_id": company_id,
            "role": role,
            "permissions": ["*"]
        }
        return UserManager.generate_token(user)

    @staticmethod
    def get_or_create_dev_token(tenant_id: str = "tnt_primary", company_id: str = "comp_primary") -> str:
        """Issues an authenticated developer token for local/dev workloads."""
        user = {
            "user_id": "usr_dev_bootstrap",
            "tenant_id": tenant_id,
            "company_id": company_id,
            "role": UserRole.OWNER,
            "permissions": ["*"]
        }
        return UserManager.generate_token(user, expires_in_seconds=86400 * 30)

token_manager = UserManager

class AuthorizationEnforcer:
    @staticmethod
    def require_tenant(token_payload: Optional[Dict[str, Any]], requested_tenant_id: str) -> bool:
        """
        Constitutional Invariant: UNAUTHENTICATED REQUEST != TENANT IDENTITY.
        Blocks cross-tenant access and header spoofing.
        """
        if not token_payload:
            return False
        # Global admin can inspect all tenants
        if token_payload.get("role") == UserRole.GLOBAL_ADMIN:
            return True
        return token_payload.get("tenant_id") == requested_tenant_id

    @staticmethod
    def can_approve(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.EXECUTIVE, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def can_mutate_governance(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def can_view_reports(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.EXECUTIVE, UserRole.MANAGER, UserRole.AUDITOR, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def can_trip_killswitch(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.EXECUTIVE, UserRole.AUDITOR, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def can_manage_credentials(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def can_execute_missions(role: str) -> bool:
        return role in [UserRole.OWNER, UserRole.EXECUTIVE, UserRole.MANAGER, UserRole.OPERATOR, UserRole.SYSTEM_AGENT, UserRole.GLOBAL_ADMIN]

    @staticmethod
    def enforce_tenant_boundary(token_payload: Optional[Dict[str, Any]], requested_tenant_id: str):
        if not AuthorizationEnforcer.require_tenant(token_payload, requested_tenant_id):
            raise AuthExceptions.TenantIsolationViolation(f"Cross-tenant access prohibited for tenant '{requested_tenant_id}'")

TenantContext = AuthorizationEnforcer



# ==============================================================================
# Step 11 Phase 1: Server Sessions, CSRF, Email Verification, Reset, Passkeys,
#                  Invitations, OAuth CSRF State & Governed Account Lifecycle
# ==============================================================================

_TEST_EMAIL_OUTBOX: deque = deque(maxlen=250)


def _is_test_outbox_allowed() -> bool:
    app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
    if app_env in ("staging", "production", "prod"):
        return False
    if os.environ.get("ZONATA_STRICT_AUTH", "0") == "1" or os.environ.get("ZONATA_PRODUCTION", "0") == "1":
        return False
    return os.environ.get("ZONATA_TEST_MODE", "0") == "1"


def get_test_outbox_messages(email: Optional[str] = None) -> List[Dict[str, Any]]:
    if not _is_test_outbox_allowed():
        return []
    msgs = list(_TEST_EMAIL_OUTBOX)
    if email:
        target = email.strip().lower()
        msgs = [m for m in msgs if m.get("email") == target]
    return msgs


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _b64url_decode_bytes(val: str) -> bytes:
    s = str(val or "").strip()
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _b64url_encode_bytes(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _send_transactional_email(to_email: str, subject: str, body_text: str) -> str:
    """Honest SMTP delivery adapter; returns NOT_CONFIGURED when unconfigured."""
    host = (
        os.environ.get("ZONATA_SMTP_HOST")
        or os.environ.get("SMTP_HOST")
        or ""
    ).strip()
    if not host:
        return "NOT_CONFIGURED"
    try:
        port = int(os.environ.get("ZONATA_SMTP_PORT") or os.environ.get("SMTP_PORT") or 587)
    except (TypeError, ValueError):
        port = 587
    sender = (os.environ.get("ZONATA_SMTP_FROM") or "no-reply@zonata.internal").strip()
    username = os.environ.get("ZONATA_SMTP_USERNAME", "").strip()
    password = os.environ.get("ZONATA_SMTP_PASSWORD", "")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context()) as srv:
                if username:
                    srv.login(username, password)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as srv:
                if os.environ.get("ZONATA_SMTP_TLS", "1") == "1":
                    srv.starttls(context=ssl.create_default_context())
                if username:
                    srv.login(username, password)
                srv.send_message(msg)
        return "SENT"
    except Exception:
        return "FAILED"


class SessionManager:
    ACCESS_TTL_SECONDS = 900
    REFRESH_TTL_SECONDS = 86400 * 30

    @staticmethod
    def sign_csrf(session_id: str) -> str:
        nonce = secrets.token_hex(16)
        key = hmac.new(get_auth_secret_key(), b"zonata-csrf-v1", hashlib.sha256).digest()
        sig = hmac.new(key, f"{session_id}:{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        return f"{nonce}.{sig}"

    @staticmethod
    def verify_csrf(csrf_token: str, session_id: str) -> bool:
        if not csrf_token or "." not in csrf_token or not session_id:
            return False
        nonce, sig = csrf_token.split(".", 1)
        key = hmac.new(get_auth_secret_key(), b"zonata-csrf-v1", hashlib.sha256).digest()
        expected = hmac.new(key, f"{session_id}:{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        return hmac.compare_digest(sig, expected)

    @classmethod
    def create_session(
        cls,
        user: Dict[str, Any],
        auth_method: str = "password",
        device_label: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        mfa_verified: bool = False,
        access_ttl: int = ACCESS_TTL_SECONDS,
        refresh_ttl: int = REFRESH_TTL_SECONDS,
    ) -> Dict[str, Any]:
        session_id = f"sess_{uuid.uuid4().hex[:16]}"
        family_id = f"fam_{uuid.uuid4().hex[:16]}"
        refresh_token = f"rtok_{secrets.token_urlsafe(36)}"
        refresh_hash = _sha256_hex(refresh_token)
        now = time.time()
        expires_at = now + refresh_ttl

        user_with_sid = dict(user)
        user_with_sid["sid"] = session_id
        access_token = UserManager.generate_token(user_with_sid, expires_in_seconds=access_ttl, session_id=session_id)
        access_payload = json.loads(access_token.rsplit(".", 1)[0])
        tok_id = access_payload["token_id"]
        csrf_token = cls.sign_csrf(session_id)

        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO auth_sessions (
                    session_id, user_id, tenant_id, company_id, current_token_id,
                    refresh_token_hash, previous_refresh_token_hash, refresh_family_id,
                    device_label, ip_address, user_agent, mfa_verified, auth_method,
                    status, created_at, last_seen_at, expires_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, NULL)
                """,
                (
                    session_id,
                    user["user_id"],
                    user["tenant_id"],
                    user.get("company_id", "comp_primary"),
                    tok_id,
                    refresh_hash,
                    family_id,
                    device_label or "Web Browser",
                    ip_address or "127.0.0.1",
                    (user_agent or "")[:256],
                    1 if mfa_verified else 0,
                    auth_method,
                    now,
                    now,
                    expires_at,
                ),
            )
            conn.commit()

        return {
            "session_id": session_id,
            "access_token": access_token,
            "expires_in": access_ttl,
            "refresh_token": refresh_token,
            "refresh_expires_in": refresh_ttl,
            "csrf_token": csrf_token,
        }

    @classmethod
    def get_session_by_refresh_token(cls, refresh_token: str) -> Optional[Dict[str, Any]]:
        if not refresh_token:
            return None
        r_hash = _sha256_hex(refresh_token)
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT session_id, user_id, tenant_id, status, expires_at FROM auth_sessions WHERE refresh_token_hash = ? OR previous_refresh_token_hash = ?",
                (r_hash, r_hash),
            ).fetchone()
        return dict(row) if row else None

    @classmethod
    def is_session_active(cls, session_id: str) -> bool:
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT status, expires_at FROM auth_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            if not row:
                return False
            r = dict(row)
            return r.get("status") == "ACTIVE" and float(r.get("expires_at") or 0) > time.time()
        except Exception:
            return False

    @classmethod
    def is_session_revoked(cls, session_id: str) -> bool:
        """Returns True when session exists in auth_sessions and is revoked/expired (for external IdP sync)."""
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT status, expires_at FROM auth_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            if not row:
                return False
            r = dict(row)
            return r.get("status") != "ACTIVE" or float(r.get("expires_at") or 0) <= time.time()
        except Exception:
            return True

    @classmethod
    def rotate_refresh_token(cls, refresh_token: str) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        if not refresh_token:
            return False, None, "Missing refresh token"
        r_hash = _sha256_hex(refresh_token)
        now = time.time()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM auth_sessions WHERE refresh_token_hash = ?",
                (r_hash,),
            ).fetchone()
            if not row:
                reused = conn.execute(
                    "SELECT * FROM auth_sessions WHERE previous_refresh_token_hash = ?",
                    (r_hash,),
                ).fetchone()
                if reused:
                    reused_dict = dict(reused)
                    fam = reused_dict["refresh_family_id"]
                    fam_rows = conn.execute(
                        "SELECT session_id, current_token_id FROM auth_sessions WHERE refresh_family_id = ?",
                        (fam,),
                    ).fetchall()
                    conn.execute(
                        "UPDATE auth_sessions SET status = 'REVOKED_REUSE', revoked_at = ? WHERE refresh_family_id = ?",
                        (now, fam),
                    )
                    conn.commit()
                    for fr in fam_rows:
                        tid = dict(fr).get("current_token_id")
                        if tid:
                            TokenRevocationStore.revoke(tid)
                    return False, None, "TOKEN_REUSE_DETECTED"
                return False, None, "Invalid refresh token"

            sess = dict(row)
            if sess.get("status") != "ACTIVE" or float(sess.get("expires_at") or 0) <= now:
                return False, None, "Session expired or revoked"

            urow = conn.execute(
                "SELECT * FROM users WHERE user_id = ? AND status = 'ACTIVE'",
                (sess["user_id"],),
            ).fetchone()
            if not urow:
                return False, None, "User no longer active"
            u = dict(urow)

        new_refresh = f"rtok_{secrets.token_urlsafe(36)}"
        new_r_hash = _sha256_hex(new_refresh)
        user_payload = {
            "user_id": u["user_id"],
            "tenant_id": u["tenant_id"],
            "company_id": sess.get("company_id") or f"comp_{u['tenant_id']}",
            "email": u["email"],
            "name": u["name"],
            "role": u["role"],
            "permissions": ["*"] if u["role"] == UserRole.OWNER else ["read", "execute"],
            "principal_type": u.get("principal_type") or "HUMAN",
            "sid": sess["session_id"],
        }
        new_access = UserManager.generate_token(
            user_payload, expires_in_seconds=cls.ACCESS_TTL_SECONDS, session_id=sess["session_id"]
        )
        new_tok_id = json.loads(new_access.rsplit(".", 1)[0])["token_id"]
        new_csrf = cls.sign_csrf(sess["session_id"])

        with db.get_connection() as conn:
            cur = conn.execute(
                """
                UPDATE auth_sessions
                SET previous_refresh_token_hash = ?,
                    refresh_token_hash = ?,
                    current_token_id = ?,
                    last_seen_at = ?
                WHERE session_id = ? AND status = 'ACTIVE' AND refresh_token_hash = ?
                """,
                (r_hash, new_r_hash, new_tok_id, now, sess["session_id"], r_hash),
            )
            conn.commit()
            if cur.rowcount == 0:
                TokenRevocationStore.revoke(new_tok_id)
                return False, None, "Concurrent refresh collision"

        if sess.get("current_token_id"):
            TokenRevocationStore.revoke(sess["current_token_id"])

        return True, {
            "session_id": sess["session_id"],
            "access_token": new_access,
            "expires_in": cls.ACCESS_TTL_SECONDS,
            "refresh_token": new_refresh,
            "refresh_expires_in": max(1, int(float(sess["expires_at"]) - now)),
            "csrf_token": new_csrf,
            "user": user_payload,
        }, "OK"

    @classmethod
    def list_sessions(cls, user_id: str, tenant_id: str, current_sid: Optional[str] = None) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT session_id, device_label, ip_address, auth_method, mfa_verified, status,
                       created_at, last_seen_at, expires_at, revoked_at
                FROM auth_sessions
                WHERE user_id = ? AND tenant_id = ?
                ORDER BY created_at DESC
                """,
                (user_id, tenant_id),
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["is_current"] = bool(current_sid and d["session_id"] == current_sid)
            out.append(d)
        return out

    @classmethod
    def revoke_session_by_id(cls, session_id: str) -> None:
        now = time.time()
        tok_id = None
        try:
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT current_token_id FROM auth_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if row:
                    tok_id = dict(row).get("current_token_id")
                conn.execute(
                    "UPDATE auth_sessions SET status = 'REVOKED', revoked_at = ? WHERE session_id = ? AND status = 'ACTIVE'",
                    (now, session_id),
                )
                conn.commit()
        except Exception:
            pass
        if tok_id:
            TokenRevocationStore.revoke(tok_id)

    @classmethod
    def revoke_all_user_sessions(cls, user_id: str, tenant_id: Optional[str] = None) -> int:
        now = time.time()
        tok_ids: List[str] = []
        count = 0
        with db.get_connection() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT session_id, current_token_id FROM auth_sessions WHERE user_id = ? AND tenant_id = ? AND status = 'ACTIVE'",
                    (user_id, tenant_id),
                ).fetchall()
                conn.execute(
                    "UPDATE auth_sessions SET status = 'REVOKED', revoked_at = ? WHERE user_id = ? AND tenant_id = ? AND status = 'ACTIVE'",
                    (now, user_id, tenant_id),
                )
            else:
                rows = conn.execute(
                    "SELECT session_id, current_token_id FROM auth_sessions WHERE user_id = ? AND status = 'ACTIVE'",
                    (user_id,),
                ).fetchall()
                conn.execute(
                    "UPDATE auth_sessions SET status = 'REVOKED', revoked_at = ? WHERE user_id = ? AND status = 'ACTIVE'",
                    (now, user_id),
                )
            tok_rows = conn.execute(
                "SELECT token_id FROM auth_token_owners WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            conn.commit()
        for r in rows:
            count += 1
            if dict(r).get("current_token_id"):
                tok_ids.append(dict(r)["current_token_id"])
        for tr in tok_rows:
            tok_ids.append(dict(tr)["token_id"])
        for tid in set(tok_ids):
            TokenRevocationStore.revoke(tid)
        return count


class VerificationTokenManager:
    @staticmethod
    def issue_token(
        token_type: str,
        user_id: str,
        tenant_id: str,
        email: str,
        ttl_seconds: int = 86400,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        raw_token = f"{'vtok' if token_type == 'EMAIL_VERIFY' else 'rstk'}_{secrets.token_urlsafe(32)}"
        tok_hash = _sha256_hex(raw_token)
        now = time.time()
        expires_at = now + ttl_seconds
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO auth_verification_tokens (
                    token_hash, token_type, user_id, tenant_id, email, expires_at, used_at, created_at, correlation_id
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (tok_hash, token_type, user_id, tenant_id, email.strip().lower(), expires_at, now, correlation_id),
            )
            conn.commit()

        subject = "Verify your ZONATA account email" if token_type == "EMAIL_VERIFY" else "Reset your ZONATA password"
        delivery_status = _send_transactional_email(
            email,
            subject,
            f"Use this single-use verification token (valid for {ttl_seconds // 60} minutes): {raw_token}",
        )
        if _is_test_outbox_allowed():
            _TEST_EMAIL_OUTBOX.append({
                "email": email.strip().lower(),
                "token_type": token_type,
                "token": raw_token,
                "expires_at": expires_at,
                "created_at": now,
                "delivery_status": delivery_status,
            })
        return {"delivery_status": delivery_status, "expires_at": expires_at}

    @staticmethod
    def consume_token(token_type: str, raw_token: str) -> Optional[Dict[str, Any]]:
        if not raw_token:
            return None
        tok_hash = _sha256_hex(raw_token.strip())
        now = time.time()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM auth_verification_tokens WHERE token_hash = ? AND token_type = ?",
                (tok_hash, token_type),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            if rec.get("used_at") is not None or float(rec.get("expires_at") or 0) <= now:
                return None
            cur = conn.execute(
                "UPDATE auth_verification_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
                (now, tok_hash, now),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
        return rec


class OAuthStateManager:
    @staticmethod
    def create_state(redirect_after: str = "/") -> str:
        raw_state = f"st_{secrets.token_urlsafe(24)}"
        state_hash = _sha256_hex(raw_state)
        now = time.time()
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO oauth_state_nonces (state_hash, nonce, redirect_after, expires_at, used_at, created_at) VALUES (?, ?, ?, ?, NULL, ?)",
                (state_hash, secrets.token_hex(8), redirect_after, now + 600, now),
            )
            conn.commit()
        return raw_state

    @staticmethod
    def consume_state(raw_state: str, cookie_state: Optional[str]) -> bool:
        if not raw_state or not cookie_state or not hmac.compare_digest(raw_state, cookie_state):
            return False
        state_hash = _sha256_hex(raw_state)
        now = time.time()
        with db.get_connection() as conn:
            cur = conn.execute(
                "UPDATE oauth_state_nonces SET used_at = ? WHERE state_hash = ? AND used_at IS NULL AND expires_at > ?",
                (now, state_hash, now),
            )
            conn.commit()
            return cur.rowcount > 0


def _decode_cbor_item(buf: bytes, offset: int = 0) -> Tuple[Any, int]:
    """Minimal RFC 8949 CBOR decoder for WebAuthn attestationObject / COSE EC2 keys."""
    if offset >= len(buf):
        raise ValueError("Unexpected end of CBOR input")
    initial = buf[offset]
    offset += 1
    major = initial >> 5
    addl = initial & 0x1F

    def _read_uint(ai: int, pos: int) -> Tuple[int, int]:
        if ai < 24:
            return ai, pos
        if ai == 24:
            return buf[pos], pos + 1
        if ai == 25:
            return struct.unpack(">H", buf[pos:pos + 2])[0], pos + 2
        if ai == 26:
            return struct.unpack(">I", buf[pos:pos + 4])[0], pos + 4
        if ai == 27:
            return struct.unpack(">Q", buf[pos:pos + 8])[0], pos + 8
        raise ValueError(f"Unsupported CBOR additional info: {ai}")

    if major == 0:
        return _read_uint(addl, offset)
    if major == 1:
        val, offset = _read_uint(addl, offset)
        return -1 - val, offset
    if major == 2:
        length, offset = _read_uint(addl, offset)
        return buf[offset:offset + length], offset + length
    if major == 3:
        length, offset = _read_uint(addl, offset)
        return buf[offset:offset + length].decode("utf-8"), offset + length
    if major == 4:
        length, offset = _read_uint(addl, offset)
        arr = []
        for _ in range(length):
            item, offset = _decode_cbor_item(buf, offset)
            arr.append(item)
        return arr, offset
    if major == 5:
        length, offset = _read_uint(addl, offset)
        mp = {}
        for _ in range(length):
            k, offset = _decode_cbor_item(buf, offset)
            v, offset = _decode_cbor_item(buf, offset)
            mp[k] = v
        return mp, offset
    if major == 7:
        if addl == 20:
            return False, offset
        if addl == 21:
            return True, offset
        if addl in (22, 23):
            return None, offset
    raise ValueError(f"Unsupported CBOR major type {major}")


def _extract_cose_ec2_spki_b64(cose_bytes: bytes) -> Tuple[str, int]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    cose_map, _ = _decode_cbor_item(cose_bytes, 0)
    if not isinstance(cose_map, dict) or cose_map.get(1) != 2 or cose_map.get(3) != -7 or cose_map.get(-1) != 1:
        raise ValueError("Unsupported passkey COSE key (only ES256 P-256 supported)")
    x = int.from_bytes(cose_map[-2], "big")
    y = int.from_bytes(cose_map[-3], "big")
    pub = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
    spki = pub.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(spki).decode("ascii"), -7


class PasskeyManager:
    CHALLENGE_TTL = 300

    @classmethod
    def create_registration_options(cls, user: Dict[str, Any], rp_id: str) -> Dict[str, Any]:
        cid = f"wac_{uuid.uuid4().hex[:16]}"
        challenge_b64 = _b64url_encode_bytes(os.urandom(32))
        now = time.time()
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO auth_webauthn_challenges (
                    challenge_id, challenge_b64, flow, rp_id, user_id, tenant_id, email, expires_at, used_at, created_at
                ) VALUES (?, ?, 'register', ?, ?, ?, ?, ?, NULL, ?)
                """,
                (cid, challenge_b64, rp_id, user["user_id"], user["tenant_id"], user.get("email"), now + cls.CHALLENGE_TTL, now),
            )
            conn.commit()
        return {
            "challenge_id": cid,
            "challenge": challenge_b64,
            "rp": {"name": "ZONATA", "id": rp_id},
            "user": {
                "id": _b64url_encode_bytes(user["user_id"].encode("utf-8")),
                "name": user.get("email") or user["user_id"],
                "displayName": user.get("name") or user.get("email") or "Owner",
            },
            "pubKeyCredParams": [{"type": "public-key", "alg": -7}],
            "timeout": cls.CHALLENGE_TTL * 1000,
            "attestation": "none",
        }

    @staticmethod
    def _origin_ok(origin: str, rp_id: str, allowed_origins: Optional[Set[str]] = None) -> bool:
        import urllib.parse
        if not origin or not rp_id:
            return False
        try:
            parsed = urllib.parse.urlparse(origin)
        except Exception:
            return False
        if parsed.scheme not in ("https", "http"):
            return False
        host = (parsed.hostname or "").lower()
        if not host:
            return False
        app_env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
        if app_env in ("staging", "production", "prod") and parsed.scheme != "https" and host not in ("localhost", "127.0.0.1"):
            return False
        if host == rp_id.lower():
            return True
        if allowed_origins:
            clean_allowed = set()
            for a in allowed_origins:
                ap = urllib.parse.urlparse(a)
                clean_allowed.add(f"{ap.scheme}://{ap.netloc}".lower())
            if f"{parsed.scheme}://{parsed.netloc}".lower() in clean_allowed:
                return True
        return False

    @classmethod
    def verify_registration(
        cls,
        user: Dict[str, Any],
        rp_id: str,
        payload: Dict[str, Any],
        allowed_origins: Optional[Set[str]] = None,
    ) -> Tuple[bool, int, Dict[str, Any]]:
        challenge_id = str(payload.get("challenge_id") or "")
        credential_id = str(payload.get("credential_id") or "")
        if not challenge_id or not credential_id:
            return False, 400, {"error": "Missing challenge_id or credential_id"}

        now = time.time()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM auth_webauthn_challenges WHERE challenge_id = ? AND flow = 'register'",
                (challenge_id,),
            ).fetchone()
            if not row:
                return False, 400, {"error": "Passkey registration challenge not found"}
            ch = dict(row)
            if ch.get("user_id") != user["user_id"] or ch.get("used_at") is not None or float(ch["expires_at"]) <= now:
                return False, 400, {"error": "Passkey challenge expired or already used"}
            cur = conn.execute(
                "UPDATE auth_webauthn_challenges SET used_at = ? WHERE challenge_id = ? AND used_at IS NULL",
                (now, challenge_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return False, 400, {"error": "Passkey challenge already consumed"}

        try:
            client_data = json.loads(_b64url_decode_bytes(payload["client_data_json_b64"]).decode("utf-8"))
        except Exception:
            return False, 400, {"error": "Invalid WebAuthn clientDataJSON"}

        if client_data.get("type") != "webauthn.create" or client_data.get("challenge") != ch["challenge_b64"]:
            return False, 400, {"error": "WebAuthn challenge mismatch"}
        if not cls._origin_ok(str(client_data.get("origin") or ""), ch["rp_id"], allowed_origins):
            return False, 403, {"error": "WebAuthn origin mismatch"}

        auth_data: Optional[bytes] = None
        spki_b64 = str(payload.get("public_key_spki_b64") or "").strip()
        alg = -7

        if payload.get("attestation_object_b64"):
            try:
                att_obj, _ = _decode_cbor_item(_b64url_decode_bytes(payload["attestation_object_b64"]), 0)
                auth_data = att_obj["authData"]
                attested_data = auth_data[37:]
                cred_id_len = struct.unpack(">H", attested_data[16:18])[0]
                cose_bytes = attested_data[18 + cred_id_len:]
                if not spki_b64:
                    spki_b64, alg = _extract_cose_ec2_spki_b64(cose_bytes)
            except Exception as exc:
                return False, 400, {"error": f"Invalid attestationObject: {type(exc).__name__}"}
        elif payload.get("authenticator_data_b64"):
            try:
                auth_data = _b64url_decode_bytes(payload["authenticator_data_b64"])
            except Exception:
                return False, 400, {"error": "Invalid authenticatorData"}

        if not auth_data or len(auth_data) < 37 or not spki_b64:
            return False, 400, {"error": "Missing WebAuthn authenticatorData or public key"}

        expected_rp_hash = hashlib.sha256(ch["rp_id"].encode("utf-8")).digest()
        if not hmac.compare_digest(auth_data[:32], expected_rp_hash):
            return False, 403, {"error": "WebAuthn rpIdHash mismatch"}
        if (auth_data[32] & 0x01) == 0:
            return False, 400, {"error": "WebAuthn user-present flag missing"}
        sign_count = struct.unpack(">I", auth_data[33:37])[0]

        try:
            from cryptography.hazmat.primitives import serialization
            serialization.load_der_public_key(base64.b64decode(spki_b64))
        except Exception:
            return False, 400, {"error": "Invalid SPKI public key"}

        label = str(payload.get("label") or "Passkey")[:64]
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO user_passkeys (
                    credential_id, user_id, tenant_id, public_key_spki_b64, sign_count, algorithm, rp_id, label, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (credential_id, user["user_id"], user["tenant_id"], spki_b64, sign_count, alg, ch["rp_id"], label, now),
            )
            conn.commit()
        return True, 201, {"registered": True, "credential_id": credential_id, "label": label}

    @classmethod
    def create_authentication_options(cls, email: Optional[str], rp_id: str) -> Dict[str, Any]:
        cid = f"wac_{uuid.uuid4().hex[:16]}"
        challenge_b64 = _b64url_encode_bytes(os.urandom(32))
        now = time.time()
        clean_email = (email or "").strip().lower() or None
        allow_creds = []
        if clean_email:
            with db.get_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT p.credential_id
                    FROM user_passkeys p
                    JOIN users u ON u.user_id = p.user_id
                    WHERE u.email = ? AND u.status = 'ACTIVE' AND p.revoked_at IS NULL
                    """,
                    (clean_email,),
                ).fetchall()
            allow_creds = [{"type": "public-key", "id": dict(r)["credential_id"]} for r in rows]

        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO auth_webauthn_challenges (
                    challenge_id, challenge_b64, flow, rp_id, user_id, tenant_id, email, expires_at, used_at, created_at
                ) VALUES (?, ?, 'authenticate', ?, NULL, NULL, ?, ?, NULL, ?)
                """,
                (cid, challenge_b64, rp_id, clean_email, now + cls.CHALLENGE_TTL, now),
            )
            conn.commit()
        return {
            "challenge_id": cid,
            "challenge": challenge_b64,
            "rpId": rp_id,
            "timeout": cls.CHALLENGE_TTL * 1000,
            "allowCredentials": allow_creds,
            "userVerification": "preferred",
        }

    @classmethod
    def verify_authentication(
        cls,
        rp_id: str,
        payload: Dict[str, Any],
        allowed_origins: Optional[Set[str]] = None,
    ) -> Tuple[bool, int, Dict[str, Any]]:
        challenge_id = str(payload.get("challenge_id") or "")
        credential_id = str(payload.get("credential_id") or "")
        if not challenge_id or not credential_id:
            return False, 400, {"error": "Missing challenge_id or credential_id"}

        now = time.time()
        with db.get_connection() as conn:
            ch_row = conn.execute(
                "SELECT * FROM auth_webauthn_challenges WHERE challenge_id = ? AND flow = 'authenticate'",
                (challenge_id,),
            ).fetchone()
            if not ch_row:
                return False, 401, {"error": "Invalid passkey challenge"}
            ch = dict(ch_row)
            if ch.get("used_at") is not None or float(ch["expires_at"]) <= now:
                return False, 401, {"error": "Passkey challenge expired or already used"}
            cur = conn.execute(
                "UPDATE auth_webauthn_challenges SET used_at = ? WHERE challenge_id = ? AND used_at IS NULL",
                (now, challenge_id),
            )
            pk_row = conn.execute(
                "SELECT * FROM user_passkeys WHERE credential_id = ? AND revoked_at IS NULL",
                (credential_id,),
            ).fetchone()
            conn.commit()
            if cur.rowcount == 0:
                return False, 401, {"error": "Passkey challenge already used"}
            if not pk_row:
                return False, 401, {"error": "Passkey credential not found"}
            pk = dict(pk_row)
            urow = conn.execute(
                "SELECT * FROM users WHERE user_id = ? AND status = 'ACTIVE'",
                (pk["user_id"],),
            ).fetchone()
            if not urow:
                return False, 401, {"error": "Account unavailable"}
            user_dict = dict(urow)

        if str(user_dict.get("principal_type") or "HUMAN").upper() in ("AI_EMPLOYEE", "AGENT", "SYSTEM_AGENT"):
            return False, 403, {"error": "AI employees cannot sign in interactively"}

        try:
            client_bytes = _b64url_decode_bytes(payload["client_data_json_b64"])
            client_data = json.loads(client_bytes.decode("utf-8"))
            auth_data = _b64url_decode_bytes(payload["authenticator_data_b64"])
            signature = _b64url_decode_bytes(payload["signature_b64"])
        except Exception:
            return False, 400, {"error": "Malformed passkey assertion payload"}

        if client_data.get("type") != "webauthn.get" or client_data.get("challenge") != ch["challenge_b64"]:
            return False, 401, {"error": "WebAuthn challenge mismatch"}
        if not cls._origin_ok(str(client_data.get("origin") or ""), pk["rp_id"], allowed_origins):
            return False, 403, {"error": "WebAuthn origin mismatch"}
        if len(auth_data) < 37 or not hmac.compare_digest(
            auth_data[:32], hashlib.sha256(pk["rp_id"].encode("utf-8")).digest()
        ):
            return False, 401, {"error": "WebAuthn authenticator rpIdHash mismatch"}
        if (auth_data[32] & 0x01) == 0:
            return False, 401, {"error": "WebAuthn user-present flag missing"}

        new_sign_count = struct.unpack(">I", auth_data[33:37])[0]
        old_sign_count = int(pk.get("sign_count") or 0)
        if (old_sign_count > 0 or new_sign_count > 0) and new_sign_count <= old_sign_count:
            return False, 401, {"error": "Cloned passkey detected (sign_count regression)"}

        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec

            pub = serialization.load_der_public_key(base64.b64decode(pk["public_key_spki_b64"]))
            signed_payload = auth_data + hashlib.sha256(client_bytes).digest()
            pub.verify(signature, signed_payload, ec.ECDSA(hashes.SHA256()))
        except Exception:
            return False, 401, {"error": "Passkey signature verification failed"}

        with db.get_connection() as conn:
            conn.execute(
                "UPDATE user_passkeys SET sign_count = ?, last_used_at = ? WHERE credential_id = ?",
                (new_sign_count, now, credential_id),
            )
            conn.commit()
        return True, 200, {"user": user_dict, "credential_id": credential_id}


class InvitationManager:
    ALLOWED_HUMAN_ROLES = {
        UserRole.OWNER,
        UserRole.EXECUTIVE,
        UserRole.MANAGER,
        UserRole.OPERATOR,
        UserRole.OBSERVER,
        UserRole.AUDITOR,
    }

    @classmethod
    def create_invitation(
        cls,
        actor_ctx: Dict[str, Any],
        email: str,
        role: str,
        company_id: Optional[str] = None,
        expires_hours: int = 72,
    ) -> Tuple[bool, int, Dict[str, Any]]:
        if actor_ctx.get("role") not in (UserRole.OWNER, UserRole.EXECUTIVE, UserRole.GLOBAL_ADMIN):
            return False, 403, {"error": "Only Owners or Executives can invite teammates"}
        clean_role = str(role or UserRole.OPERATOR).strip().upper()
        if clean_role not in cls.ALLOWED_HUMAN_ROLES:
            return False, 400, {"error": f"Invalid human role '{clean_role}'. AI/system agent roles cannot be invited here."}
        clean_email = str(email or "").strip().lower()
        if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
            return False, 400, {"error": "Valid email required"}

        raw_tok = f"inv_{secrets.token_urlsafe(24)}"
        inv_id = f"invi_{uuid.uuid4().hex[:12]}"
        now = time.time()
        tenant_id = actor_ctx["tenant_id"]
        target_company = company_id or actor_ctx.get("company_id") or f"comp_{tenant_id}"

        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tenant_invitations (
                    invitation_id, tenant_id, company_id, email, role, principal_type,
                    invited_by_user_id, token_hash, status, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, 'HUMAN', ?, ?, 'PENDING', ?, ?)
                """,
                (inv_id, tenant_id, target_company, clean_email, clean_role, actor_ctx["user_id"], _sha256_hex(raw_tok), now + expires_hours * 3600, now),
            )
            conn.commit()

        delivery = _send_transactional_email(
            clean_email,
            "You were invited to join a ZONATA workspace",
            f"Invitation token (valid {expires_hours}h): {raw_tok}",
        )
        return True, 201, {
            "invitation_id": inv_id,
            "email": clean_email,
            "role": clean_role,
            "principal_type": "HUMAN",
            "tenant_id": tenant_id,
            "company_id": target_company,
            "invite_token": raw_tok,
            "delivery_status": delivery,
        }

    @classmethod
    def accept_invitation(cls, raw_token: str, name: str, password: str) -> Tuple[bool, int, Dict[str, Any]]:
        if not raw_token or not password or len(password) < 8:
            return False, 400, {"error": "Valid invitation token and password (>= 8 chars) required"}
        tok_hash = _sha256_hex(raw_token.strip())
        now = time.time()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM tenant_invitations WHERE token_hash = ? AND status = 'PENDING'",
                (tok_hash,),
            ).fetchone()
            if not row:
                return False, 400, {"error": "Invitation invalid or already used"}
            inv = dict(row)
            if float(inv["expires_at"]) <= now:
                return False, 400, {"error": "Invitation expired"}
            existing = conn.execute(
                "SELECT user_id FROM users WHERE email = ? AND status = 'ACTIVE'",
                (inv["email"],),
            ).fetchone()
            if existing:
                return False, 409, {"error": "An active account already uses this email"}
            cur = conn.execute(
                "UPDATE tenant_invitations SET status = 'ACCEPTED', accepted_at = ? WHERE invitation_id = ? AND status = 'PENDING'",
                (now, inv["invitation_id"]),
            )
            conn.commit()
            if cur.rowcount == 0:
                return False, 400, {"error": "Invitation already accepted"}

        user = UserManager.create_user_with_credentials(
            tenant_id=inv["tenant_id"],
            email=inv["email"],
            name=name.strip() or inv["email"].split("@")[0],
            password=password,
            role=inv["role"],
            company_id=inv.get("company_id"),
            principal_type="HUMAN",
            email_verified=1,
        )
        return True, 201, {"user": user, "invitation_id": inv["invitation_id"]}


class AccountLifecycleManager:
    @staticmethod
    def export_account(actor_ctx: Dict[str, Any]) -> Dict[str, Any]:
        uid = actor_ctx["user_id"]
        tid = actor_ctx["tenant_id"]
        with db.get_connection() as conn:
            urow = conn.execute(
                "SELECT user_id, tenant_id, email, name, role, status, principal_type, email_verified, created_at FROM users WHERE user_id = ? AND tenant_id = ?",
                (uid, tid),
            ).fetchone()
            comps = conn.execute(
                "SELECT company_id, name, country, industry, company_type, status, currency, timezone, created_at FROM companies WHERE tenant_id = ?",
                (tid,),
            ).fetchall()
            pkeys = conn.execute(
                "SELECT credential_id, label, algorithm, rp_id, created_at, last_used_at FROM user_passkeys WHERE user_id = ? AND revoked_at IS NULL",
                (uid,),
            ).fetchall()
        sessions = SessionManager.list_sessions(uid, tid, actor_ctx.get("sid"))
        return {
            "exported_at": time.time(),
            "user": dict(urow) if urow else {},
            "companies": [dict(c) for c in comps],
            "passkeys": [dict(p) for p in pkeys],
            "sessions": sessions,
        }

    @staticmethod
    def delete_account(actor_ctx: Dict[str, Any], confirm_password: str) -> Tuple[bool, int, Dict[str, Any]]:
        uid = actor_ctx["user_id"]
        tid = actor_ctx["tenant_id"]
        with db.get_connection() as conn:
            cred = conn.execute("SELECT password_hash, salt FROM auth_credentials WHERE user_id = ?", (uid,)).fetchone()
        if not cred or not verify_password(confirm_password, cred["salt"], cred["password_hash"]):
            return False, 401, {"error": "Invalid confirmation password"}

        SessionManager.revoke_all_user_sessions(uid, tid)
        now = time.time()
        anon_email = f"deleted_{uid}@erased.zonata.invalid"
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE users SET status = 'DELETED', email = ?, name = 'Deleted User' WHERE user_id = ? AND tenant_id = ?",
                (anon_email, uid, tid),
            )
            conn.execute("DELETE FROM auth_credentials WHERE user_id = ?", (uid,))
            conn.execute("UPDATE user_passkeys SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, uid))
            if actor_ctx.get("role") == UserRole.OWNER:
                conn.execute(
                    "UPDATE pilot_organizations SET status = 'DEACTIVATED' WHERE tenant_id = ?",
                    (tid,),
                )
            conn.commit()
        return True, 200, {"deleted": True, "user_id": uid, "tenant_id": tid}
