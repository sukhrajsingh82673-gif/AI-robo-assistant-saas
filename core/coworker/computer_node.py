"""Prompt 06 — Persistent Co-worker Computer Node Control Plane (Ed25519, W1–W3).

Design invariants:
  - Server NEVER executes arbitrary shell/desktop commands; tasks run strictly
    on the paired outbound-polling Co-worker Node on the owner's computer.
  - One-time pairing codes are CSPRNG-generated (>= 8 chars), SHA-256 hashed at
    rest, time-bounded, strictly single-use, never logged, and protected by
    brute-force lockout (5 failures / 10 min -> 15 min lockout, HTTP 429).
  - Node identity uses **Ed25519 asymmetric cryptography**: the node generates
    its own key pair locally and sends ONLY the base64 raw 32-byte public key.
    No shared signing secret is generated, stored, or returned by the server.
  - Every node-authenticated request verifies X-Node-Id, X-Node-Key,
    X-Node-Timestamp (±300s), Ed25519 X-Node-Signature BEFORE persisting
    X-Node-Nonce (prevents unauthenticated nonce-poisoning & replay attacks).
  - Revoking a node acts as an instant kill switch: marks REVOKED, cancels
    active/queued tasks, clears public_key, and rejects all further messages.
  - Every node strictly serves ONE (tenant_id, company_id).
  - All task payloads/results/errors are redacted via TelemetrySanitizer
    before persistence or EvidenceLedger recording.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import pathlib
import secrets
import tarfile
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from core.coworker.node_policy import (
    ACTION_TO_CAPABILITY,
    NOT_IMPLEMENTED_ACTIONS,
    _setting,
    evaluate_node_task_policy,
    get_effective_node_policy,
    redact_value,
)
from core.db import db, tenant_scope
from core.evidence_service import evidence_service

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
NODE_PKG_DIR = REPO_ROOT / "coworker_node"
ONLINE_TTL_SECONDS = 120.0
MAX_CLOCK_DRIFT_SECONDS = 300.0
PAIR_MAX_FAILURES = 5
PAIR_WINDOW_SECONDS = 600.0
PAIR_LOCKOUT_SECONDS = 900.0


class NodeAuthError(PermissionError):
    """Raised on invalid, unsigned, expired, replayed, locked-out, or revoked node credentials."""


def _now() -> float:
    return time.time()


def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ensure_coworker_node_schema() -> None:
    """Ensure SQLite tables exist; on PostgreSQL migration 0049 owns DDL + forced RLS."""
    if getattr(db, "dialect", "sqlite") == "postgresql":
        return
    sql_path = REPO_ROOT / "migrations" / "common" / "0049_step12_p6_coworker_computer.sql"
    if not sql_path.exists():
        return
    script = sql_path.read_text(encoding="utf-8")
    with db.get_connection() as conn:
        for stmt in script.split(";"):
            s = stmt.strip()
            if s:
                conn.execute(s)
        # Ensure additive columns exist on older local SQLite dev DBs
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(coworker_nodes)").fetchall()}
            if "public_key" not in cols:
                conn.execute("ALTER TABLE coworker_nodes ADD COLUMN public_key TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass
        conn.commit()


def _validate_public_key_b64(public_key_b64: str) -> str:
    raw_b64 = str(public_key_b64 or "").strip()
    if not raw_b64:
        raise NodeAuthError("PUBLIC_KEY_REQUIRED: Node must supply its Ed25519 public_key (base64 raw 32 bytes).")
    try:
        key_bytes = base64.b64decode(raw_b64, validate=True)
        if len(key_bytes) != 32:
            raise ValueError("Ed25519 public key must be exactly 32 raw bytes.")
        Ed25519PublicKey.from_public_bytes(key_bytes)
    except Exception as exc:
        raise NodeAuthError(f"INVALID_PUBLIC_KEY: Invalid Ed25519 public key ({exc}).")
    return raw_b64


def _check_pairing_lockout(client_key: str) -> None:
    ck = _sha256(str(client_key or "unknown"))[:32]
    now = _now()
    with tenant_scope("__pairing__"), db.get_connection() as conn:
        row = conn.execute(
            "SELECT attempts, window_started_at, locked_until FROM coworker_pairing_lockouts WHERE client_key = ?",
            (ck,),
        ).fetchone()
        if row and row[2] and float(row[2]) > now:
            raise NodeAuthError("PAIRING_LOCKED_OUT: Too many failed pairing attempts; try again later.")


def _record_pairing_failure(client_key: str) -> None:
    ck = _sha256(str(client_key or "unknown"))[:32]
    now = _now()
    with tenant_scope("__pairing__"), db.get_connection() as conn:
        row = conn.execute(
            "SELECT attempts, window_started_at FROM coworker_pairing_lockouts WHERE client_key = ?",
            (ck,),
        ).fetchone()
        if row and (now - float(row[1] or 0.0)) <= PAIR_WINDOW_SECONDS:
            attempts = int(row[0] or 0) + 1
            win_start = float(row[1])
        else:
            attempts = 1
            win_start = now
        locked_until = (now + PAIR_LOCKOUT_SECONDS) if attempts >= PAIR_MAX_FAILURES else None
        if row:
            conn.execute(
                "UPDATE coworker_pairing_lockouts SET attempts = ?, window_started_at = ?, locked_until = ? WHERE client_key = ?",
                (attempts, win_start, locked_until, ck),
            )
        else:
            conn.execute(
                "INSERT INTO coworker_pairing_lockouts (client_key, tenant_id, attempts, window_started_at, locked_until) "
                "VALUES (?, '__pairing__', ?, ?, ?)",
                (ck, attempts, win_start, locked_until),
            )
        conn.commit()


def _clear_pairing_failures(client_key: str) -> None:
    ck = _sha256(str(client_key or "unknown"))[:32]
    with tenant_scope("__pairing__"), db.get_connection() as conn:
        conn.execute("DELETE FROM coworker_pairing_lockouts WHERE client_key = ?", (ck,))
        conn.commit()


def create_pairing_code(
    tenant_id: str,
    company_id: str,
    *,
    label: str = "",
    ttl_seconds: int = 300,
    created_by: str = "owner",
) -> Dict[str, Any]:
    """Generate a CSPRNG single-use expiring pairing code (>= 8 chars, SHA-256 hashed at rest)."""
    ensure_coworker_node_schema()
    ttl = max(1, min(int(ttl_seconds or 300), 3600))
    now = _now()
    expires_at = now + ttl
    raw_code = f"ZN-{secrets.token_hex(4).upper()}-{secrets.token_hex(4).upper()}"
    code_id = f"pair_{uuid.uuid4().hex[:12]}"
    code_hash = _sha256(raw_code)
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO coworker_pairing_codes (
                code_id, tenant_id, company_id, code_hash, label,
                expires_at, used_at, used_by_node_id, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, '', ?, ?)
            """,
            (code_id, tenant_id, company_id, code_hash, str(label or "")[:80], expires_at, created_by, now),
        )
        conn.commit()
    return {
        "code_id": code_id,
        "pairing_code": raw_code,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
    }


def _find_pairing_code_across_tenants(code_hash: str) -> Optional[Dict[str, Any]]:
    with db.get_connection() as conn:
        try:
            row = conn.execute(
                "SELECT * FROM coworker_pairing_codes WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            if row:
                return dict(row)
        except Exception:
            pass
    if getattr(db, "dialect", "sqlite") == "postgresql":
        try:
            with db.get_connection() as conn:
                tids = [r[0] for r in conn.execute("SELECT tenant_id FROM tenants").fetchall()]
            for tid in tids:
                with tenant_scope(tid), db.get_connection() as conn:
                    row = conn.execute(
                        "SELECT * FROM coworker_pairing_codes WHERE code_hash = ?",
                        (code_hash,),
                    ).fetchone()
                    if row:
                        return dict(row)
        except Exception:
            pass
    return None


def _find_node_by_id(node_id: str) -> Optional[Dict[str, Any]]:
    with db.get_connection() as conn:
        try:
            row = conn.execute("SELECT * FROM coworker_nodes WHERE node_id = ?", (node_id,)).fetchone()
            if row:
                return dict(row)
        except Exception:
            pass
    if getattr(db, "dialect", "sqlite") == "postgresql":
        try:
            with db.get_connection() as conn:
                tids = [r[0] for r in conn.execute("SELECT tenant_id FROM tenants").fetchall()]
            for tid in tids:
                with tenant_scope(tid), db.get_connection() as conn:
                    row = conn.execute("SELECT * FROM coworker_nodes WHERE node_id = ?", (node_id,)).fetchone()
                    if row:
                        return dict(row)
        except Exception:
            pass
    return None


def pair_node(
    *,
    pairing_code: str,
    public_key: str,
    label: str = "",
    platform: str = "linux",
    node_version: str = "0.1.0",
    workspace_path: str = "",
    client_key: str = "default",
) -> Dict[str, Any]:
    """Exchange a valid unused expiring pairing code for a node_id bound to an Ed25519 public key."""
    ensure_coworker_node_schema()
    _check_pairing_lockout(client_key)
    code_norm = str(pairing_code or "").strip().upper()
    if len(code_norm) < 8:
        _record_pairing_failure(client_key)
        raise NodeAuthError("PAIRING_CODE_INVALID: Pairing code must be at least 8 characters.")
    pub_b64 = _validate_public_key_b64(public_key)

    code_hash = _sha256(code_norm)
    rec = _find_pairing_code_across_tenants(code_hash)
    if not rec:
        _record_pairing_failure(client_key)
        raise NodeAuthError("PAIRING_CODE_INVALID: Pairing code not recognized.")
    now = _now()
    if rec.get("used_at") is not None:
        _record_pairing_failure(client_key)
        raise NodeAuthError("PAIRING_CODE_USED: Pairing code has already been redeemed.")
    if float(rec.get("expires_at") or 0.0) < now:
        _record_pairing_failure(client_key)
        raise NodeAuthError("PAIRING_CODE_EXPIRED: Pairing code has expired.")

    tenant_id = str(rec["tenant_id"])
    company_id = str(rec["company_id"])
    node_id = f"node_{uuid.uuid4().hex[:12]}"
    node_key = f"nk_{secrets.token_urlsafe(24)}"
    key_hash = _sha256(node_key)

    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        cur = conn.execute(
            "UPDATE coworker_pairing_codes SET used_at = ?, used_by_node_id = ? "
            "WHERE code_id = ? AND used_at IS NULL",
            (now, node_id, rec["code_id"]),
        )
        if getattr(cur, "rowcount", 0) != 1:
            raise NodeAuthError("PAIRING_CODE_USED: Pairing code was already redeemed concurrently.")
        conn.execute(
            """
            INSERT INTO coworker_nodes (
                node_id, tenant_id, company_id, label, platform, node_version,
                workspace_path, status, key_hash, public_key, signing_secret_ref, free_disk_mb,
                current_task, last_seen_at, revoked_at, revoked_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ONLINE', ?, ?, '', NULL, '', ?, NULL, '', ?, ?)
            """,
            (
                node_id, tenant_id, company_id,
                str(label or rec.get("label") or "Owner Computer")[:80],
                str(platform or "linux")[:32],
                str(node_version or "0.1.0")[:32],
                str(workspace_path or "")[:240],
                key_hash, pub_b64, now, now, now,
            ),
        )
        conn.commit()
    _clear_pairing_failures(client_key)

    try:
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="COWORKER_NODE_PAIRED",
            payload={
                "node_id": node_id,
                "label": label or rec.get("label") or "",
                "platform": platform,
                "node_version": node_version,
                "identity_alg": "Ed25519",
                "public_key_sha256": _sha256(pub_b64),
            },
        )
    except Exception:
        pass

    return {
        "node_id": node_id,
        "tenant_id": tenant_id,
        "company_id": company_id,
        "node_key": node_key,
        "identity_alg": "Ed25519",
        "status": "ONLINE",
        "paired_at": now,
    }


def verify_node_request(headers: Dict[str, str], raw_body: bytes) -> Dict[str, Any]:
    """Authenticate signed outbound node HTTP requests via Ed25519 public key + persistent nonce."""
    ensure_coworker_node_schema()
    norm = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    node_id = norm.get("x-node-id", "").strip()
    node_key = norm.get("x-node-key", "").strip()
    ts_raw = norm.get("x-node-timestamp", "").strip()
    nonce = norm.get("x-node-nonce", "").strip()
    sig_b64 = norm.get("x-node-signature", "").strip()
    if not (node_id and node_key and ts_raw and nonce and sig_b64):
        raise NodeAuthError("UNSIGNED_NODE_REQUEST: Missing required X-Node-* authentication headers.")

    try:
        ts_val = int(ts_raw)
    except ValueError:
        raise NodeAuthError("INVALID_TIMESTAMP: X-Node-Timestamp must be an integer unix timestamp.")
    now = _now()
    if abs(now - ts_val) > MAX_CLOCK_DRIFT_SECONDS:
        raise NodeAuthError("REPLAY_EXPIRED_TIMESTAMP: Timestamp drift exceeds 300s.")

    node = _find_node_by_id(node_id)
    if not node:
        raise NodeAuthError("NODE_NOT_FOUND: Unknown node_id.")
    if node.get("status") == "REVOKED" or node.get("revoked_at") is not None:
        raise NodeAuthError("NODE_REVOKED: Node has been revoked by kill switch.")
    if not hmac.compare_digest(_sha256(node_key), str(node.get("key_hash") or "")):
        raise NodeAuthError("NODE_KEY_INVALID: Node key mismatch.")

    pub_b64 = str(node.get("public_key") or "").strip()
    if not pub_b64:
        raise NodeAuthError("NODE_PUBLIC_KEY_MISSING: Node has no registered Ed25519 public key.")

    # Verify Ed25519 signature BEFORE persisting nonce (prevents unauthenticated nonce poisoning!)
    body_hash = hashlib.sha256(raw_body or b"").hexdigest()
    msg = f"{node_id}:{ts_raw}:{nonce}:{body_hash}".encode("utf-8")
    try:
        pub_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64, validate=True))
        sig_bytes = base64.b64decode(sig_b64, validate=True)
        pub_key.verify(sig_bytes, msg)
    except (InvalidSignature, ValueError, Exception):
        raise NodeAuthError("INVALID_NODE_SIGNATURE: Ed25519 signature verification failed.")

    tenant_id = str(node["tenant_id"])
    company_id = str(node["company_id"])
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        existing = conn.execute(
            "SELECT 1 FROM coworker_node_nonces WHERE node_id = ? AND nonce = ?",
            (node_id, nonce),
        ).fetchone()
        if existing:
            raise NodeAuthError("REPLAY_NONCE_DETECTED: Duplicate nonce rejected.")
        conn.execute(
            "INSERT INTO coworker_node_nonces (node_id, nonce, tenant_id, seen_at) VALUES (?, ?, ?, ?)",
            (node_id, nonce, tenant_id, now),
        )
        conn.execute("DELETE FROM coworker_node_nonces WHERE seen_at < ?", (now - 900.0,))
        conn.commit()

    return node


def record_heartbeat(node: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    now = _now()
    tid, cid, nid = node["tenant_id"], node["company_id"], node["node_id"]
    free_disk = payload.get("free_disk_mb")
    try:
        free_disk_int = int(free_disk) if free_disk is not None else None
    except (TypeError, ValueError):
        free_disk_int = None
    ver = str(payload.get("node_version") or node.get("node_version") or "0.1.0")[:32]
    cur_task = str(redact_value(payload.get("current_task") or ""))[:200]
    ws = str(payload.get("workspace_path") or node.get("workspace_path") or "")[:240]
    with tenant_scope(tid, cid), db.get_connection() as conn:
        conn.execute(
            """
            UPDATE coworker_nodes
            SET status = 'ONLINE', free_disk_mb = ?, node_version = ?, current_task = ?,
                workspace_path = ?, last_seen_at = ?, updated_at = ?
            WHERE node_id = ? AND tenant_id = ? AND company_id = ? AND status != 'REVOKED'
            """,
            (free_disk_int, ver, cur_task, ws, now, now, nid, tid, cid),
        )
        conn.commit()
    return {"ok": True, "node_id": nid, "status": "ONLINE", "last_seen_at": now}


def revoke_node(tenant_id: str, company_id: str, node_id: str, *, reason: str = "owner_kill_switch", actor_id: str = "owner") -> Optional[Dict[str, Any]]:
    """Instant kill switch: revoke node, clear public key, and cancel queued/active tasks."""
    ensure_coworker_node_schema()
    now = _now()
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM coworker_nodes WHERE node_id = ? AND tenant_id = ? AND company_id = ?",
            (node_id, tenant_id, company_id),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE coworker_nodes SET status = 'REVOKED', public_key = '', revoked_at = ?, revoked_reason = ?, current_task = '', updated_at = ? "
            "WHERE node_id = ? AND tenant_id = ? AND company_id = ?",
            (now, str(reason or "")[:200], now, node_id, tenant_id, company_id),
        )
        conn.execute(
            "UPDATE coworker_node_tasks SET status = 'CANCELLED', error_code = 'NODE_REVOKED', "
            "error_message = 'Cancelled because node was revoked.', updated_at = ? "
            "WHERE node_id = ? AND tenant_id = ? AND company_id = ? AND status IN ('QUEUED', 'DISPATCHED')",
            (now, node_id, tenant_id, company_id),
        )
        conn.commit()
    try:
        evidence_service.record_event(
            tenant_id=tenant_id,
            company_id=company_id,
            event_type="COWORKER_NODE_REVOKED",
            payload={"node_id": node_id, "reason": redact_value(reason), "actor_id": actor_id},
        )
    except Exception:
        pass
    return {"node_id": node_id, "status": "REVOKED", "revoked_at": now, "reason": reason}


def list_nodes(tenant_id: str, company_id: str) -> List[Dict[str, Any]]:
    ensure_coworker_node_schema()
    now = _now()
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        rows = conn.execute(
            "SELECT node_id, label, platform, node_version, workspace_path, status, "
            "free_disk_mb, current_task, last_seen_at, revoked_at, revoked_reason, created_at, updated_at "
            "FROM coworker_nodes WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC",
            (tenant_id, company_id),
        ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        if d["status"] != "REVOKED":
            last = float(d.get("last_seen_at") or 0.0)
            d["status"] = "ONLINE" if (now - last) <= ONLINE_TTL_SECONDS else "OFFLINE"
        d["online"] = d["status"] == "ONLINE"
        out.append(d)
    return out


def get_active_node(tenant_id: str, company_id: str, preferred_node_id: str = "") -> Optional[Dict[str, Any]]:
    nodes = [n for n in list_nodes(tenant_id, company_id) if n.get("online")]
    if not nodes:
        return None
    if preferred_node_id:
        for n in nodes:
            if n["node_id"] == preferred_node_id:
                return n
    return nodes[0]


def get_capabilities_status(tenant_id: str, company_id: str) -> Dict[str, Any]:
    """Return honest capability statuses reflecting live node connectivity, settings, & built actions."""
    nodes = list_nodes(tenant_id, company_id)
    online_nodes = [n for n in nodes if n.get("online")]
    connected = bool(online_nodes)
    active = online_nodes[0] if connected else None
    caps = []
    for cap, setting_key, label in (
        ("browser", "coworker_cap_browser", "Browser control (persistent co-worker profile)"),
        ("terminal", "coworker_cap_terminal", "Governed Linux terminal (policy-level confinement, not OS sandbox)"),
        ("desktop", "coworker_cap_desktop", "Desktop apps & workspace files"),
        ("github", "coworker_cap_github", "GitHub PR-only workflow (no push to main / merge)"),
    ):
        enabled = bool(_setting(setting_key, tenant_id, company_id, True))
        if not enabled:
            status = "DISABLED_BY_SETTING"
            detail = f"Disabled via '{setting_key}'."
        elif cap == "github":
            from core.coworker.github_pr import _resolve_github_token
            has_tok = bool(_resolve_github_token(tenant_id, company_id))
            status = "CONFIGURED" if has_tok else ("BLOCKED_NO_NODE" if not connected else "NOT_CONFIGURED")
            detail = "Fine-grained token configured (PR-only; github.commit/push on node are NOT_IMPLEMENTED)." if has_tok else "No GitHub token stored in Settings secret store."
        elif cap == "terminal":
            if not connected:
                status = "BLOCKED_NO_NODE"
                detail = "No computer connected — connect one in Settings → Co-worker. (When connected, terminal is PARTIAL: policy-level confinement only, NOT an OS sandbox.)"
            else:
                status = "PARTIAL"
                detail = f"Policy-level confinement only — NOT an OS sandbox (container/WSL sandbox required). Ready on '{active['label']}' ({active['platform']})."
        elif not connected:
            status = "BLOCKED_NO_NODE"
            detail = "No computer connected — connect one in Settings → Co-worker."
        elif cap == "browser":
            status = "UNVERIFIED_ON_REAL_HOST"
            detail = f"navigate/screenshot wired on '{active['label']}'; Playwright unverified here; click/type/upload/download/account.* are NOT_IMPLEMENTED."
        else:
            status = "PARTIAL"
            detail = f"fs.* ready on '{active['label']}'; desktop.open/install/uninstall are NOT_IMPLEMENTED."
        caps.append({"capability": cap, "label": label, "enabled": enabled, "status": status, "detail": detail})
    action_statuses: Dict[str, str] = {}
    for act in sorted(ACTION_TO_CAPABILITY.keys()):
        if act in NOT_IMPLEMENTED_ACTIONS:
            action_statuses[act] = "NOT_IMPLEMENTED"
        elif act == "terminal.exec":
            action_statuses[act] = "PARTIAL"
        elif act in ("browser.navigate", "browser.open", "browser.screenshot"):
            action_statuses[act] = "UNVERIFIED_ON_REAL_HOST"
        elif act in ("fs.read", "fs.write", "fs.list", "fs.delete"):
            action_statuses[act] = "PARTIAL" if not connected else "ONLINE"
        elif act == "github.pr":
            action_statuses[act] = "CONFIGURED"
        else:
            action_statuses[act] = "REFUSED_POLICY"
    return {
        "success": True,
        "node_connected": connected,
        "online_count": len(online_nodes),
        "total_nodes": len(nodes),
        "active_node": active,
        "capabilities": caps,
        "action_statuses": action_statuses,
    }


def submit_task(
    tenant_id: str,
    company_id: str,
    *,
    capability: str,
    action_type: str,
    payload: Dict[str, Any],
    scope: str = "COMPANY",
    node_id: str = "",
    created_by: str = "owner",
) -> Tuple[Dict[str, Any], int]:
    """Validate policy fail-closed, check live node, log redacted evidence, and queue task."""
    ensure_coworker_node_schema()
    now = _now()
    task_id = f"cwt_{uuid.uuid4().hex[:12]}"
    safe_payload = redact_value(payload or {})
    verdict = evaluate_node_task_policy(
        tenant_id=tenant_id,
        company_id=company_id,
        capability=capability,
        action_type=action_type,
        payload=payload or {},
        scope=scope,
        node_id=node_id,
    )
    ev_hash = _sha256(json.dumps({
        "task_id": task_id, "capability": capability, "action_type": action_type,
        "status": verdict.status, "code": verdict.code, "payload": safe_payload, "at": now,
    }, sort_keys=True, default=str))

    if not verdict.allowed:
        with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO coworker_node_tasks (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    payload_json, status, autonomy_tier, approval_id, result_json,
                    error_code, error_message, evidence_sha256, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '{}', ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    json.dumps(safe_payload), verdict.status, verdict.autonomy_tier,
                    verdict.code, verdict.reason, ev_hash, created_by, now, now,
                ),
            )
            conn.commit()
        try:
            evidence_service.record_event(
                tenant_id=tenant_id, company_id=company_id,
                event_type="COWORKER_ACTION_REFUSED",
                payload={"task_id": task_id, "capability": capability, "action_type": action_type, "code": verdict.code, "reason": verdict.reason, "payload": safe_payload},
            )
        except Exception:
            pass
        return ({
            "success": False,
            "task_id": task_id,
            "status": verdict.status,
            "code": verdict.code,
            "error": verdict.reason,
            "evidence_sha256": ev_hash,
        }, 403)

    if verdict.status == "HUMAN_TAKEOVER":
        with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO coworker_node_tasks (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    payload_json, status, autonomy_tier, approval_id, result_json,
                    error_code, error_message, evidence_sha256, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'HUMAN_TAKEOVER', 'HUMAN_REQUIRED', '', '{}', ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    json.dumps(safe_payload), verdict.code, verdict.reason, ev_hash, created_by, now, now,
                ),
            )
            conn.commit()
        return ({
            "success": True,
            "task_id": task_id,
            "status": "HUMAN_TAKEOVER",
            "code": verdict.code,
            "message": verdict.reason,
            "evidence_sha256": ev_hash,
        }, 202)

    # Refuse to dispatch unimplemented node actions (never silently queue!)
    if str(action_type or "").strip().lower() in NOT_IMPLEMENTED_ACTIONS:
        with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO coworker_node_tasks (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    payload_json, status, autonomy_tier, approval_id, result_json,
                    error_code, error_message, evidence_sha256, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, '', ?, ?, ?, ?, 'NOT_IMPLEMENTED', ?, '', '{}', 'NOT_IMPLEMENTED', ?, ?, ?, ?, ?)
                """,
                (
                    task_id, tenant_id, company_id, capability, scope, action_type,
                    json.dumps(safe_payload), verdict.autonomy_tier,
                    f"Action '{action_type}' is NOT_IMPLEMENTED on the co-worker node.",
                    ev_hash, created_by, now, now,
                ),
            )
            conn.commit()
        return ({
            "success": False,
            "task_id": task_id,
            "status": "NOT_IMPLEMENTED",
            "code": "NOT_IMPLEMENTED",
            "error": f"Action '{action_type}' is NOT_IMPLEMENTED on the co-worker node and will not be dispatched.",
            "evidence_sha256": ev_hash,
        }, 501)

    active = get_active_node(tenant_id, company_id, node_id)
    if not active:
        with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO coworker_node_tasks (
                    task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                    payload_json, status, autonomy_tier, approval_id, result_json,
                    error_code, error_message, evidence_sha256, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, '', ?, ?, ?, ?, 'BLOCKED_NO_NODE', ?, '', '{}', 'BLOCKED_NO_NODE',
                    'No computer connected — connect one in Settings.', ?, ?, ?, ?)
                """,
                (
                    task_id, tenant_id, company_id, capability, scope, action_type,
                    json.dumps(safe_payload), verdict.autonomy_tier, ev_hash, created_by, now, now,
                ),
            )
            conn.commit()
        return ({
            "success": False,
            "task_id": task_id,
            "status": "BLOCKED_NO_NODE",
            "code": "BLOCKED_NO_NODE",
            "error": "No computer connected — connect one in Settings → Co-worker.",
            "evidence_sha256": ev_hash,
        }, 409)

    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO coworker_node_tasks (
                task_id, tenant_id, company_id, node_id, capability, scope, action_type,
                payload_json, status, autonomy_tier, approval_id, result_json,
                error_code, error_message, evidence_sha256, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', ?, '', '{}', '', '', ?, ?, ?, ?)
            """,
            (
                task_id, tenant_id, company_id, active["node_id"], capability, scope, action_type,
                json.dumps(safe_payload), verdict.autonomy_tier, ev_hash, created_by, now, now,
            ),
        )
        conn.commit()
    return ({
        "success": True,
        "task_id": task_id,
        "node_id": active["node_id"],
        "status": "QUEUED",
        "autonomy_tier": verdict.autonomy_tier,
        "evidence_sha256": ev_hash,
    }, 201)


def poll_tasks(node: Dict[str, Any], *, max_items: int = 5) -> List[Dict[str, Any]]:
    tid, cid, nid = node["tenant_id"], node["company_id"], node["node_id"]
    now = _now()
    eff_policy = get_effective_node_policy(tid, cid)
    with tenant_scope(tid, cid), db.get_connection() as conn:
        rows = conn.execute(
            "SELECT task_id, capability, scope, action_type, payload_json, autonomy_tier, created_at "
            "FROM coworker_node_tasks "
            "WHERE tenant_id = ? AND company_id = ? AND node_id = ? AND status = 'QUEUED' "
            "ORDER BY created_at ASC LIMIT ?",
            (tid, cid, nid, max(1, min(int(max_items or 5), 20))),
        ).fetchall()
        tasks = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
            d["policy"] = eff_policy
            conn.execute(
                "UPDATE coworker_node_tasks SET status = 'DISPATCHED', updated_at = ? WHERE task_id = ? AND tenant_id = ?",
                (now, d["task_id"], tid),
            )
            tasks.append(d)
        conn.execute(
            "UPDATE coworker_nodes SET last_seen_at = ?, status = 'ONLINE', updated_at = ? WHERE node_id = ? AND tenant_id = ?",
            (now, now, nid, tid),
        )
        conn.commit()
    return tasks


def submit_task_result(node: Dict[str, Any], task_id: str, result_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Record redacted node task result, store screenshot PNG in Records → Evidence, and log evidence."""
    tid, cid, nid = node["tenant_id"], node["company_id"], node["node_id"]
    now = _now()
    raw_result = dict(result_payload or {})
    png_b64 = raw_result.pop("screenshot_png_b64", None)
    safe_result = redact_value(raw_result)
    new_status = str(safe_result.get("status") or "COMPLETED").upper()
    if new_status not in ("COMPLETED", "FAILED", "HUMAN_TAKEOVER", "REFUSED_POLICY", "NOT_IMPLEMENTED", "PARTIAL"):
        new_status = "COMPLETED"
    err_code = str(safe_result.get("error_code") or "")[:64]
    err_msg = str(safe_result.get("error_message") or "")[:300]

    # Store screenshot bytes in Records → Evidence folder with SHA-256 verification & retention
    record_doc_id = str(safe_result.get("record_doc_id") or "")[:80]
    evidence_status = ""
    shot_sha = str(safe_result.get("screenshot_sha256") or "").strip().lower()
    if shot_sha:
        days = max(1, min(int(_setting("coworker_screenshot_retention_days", tid, cid, 30) or 30), 365))
        if png_b64:
            try:
                png_bytes = base64.b64decode(str(png_b64), validate=True)
                if len(png_bytes) > 4 * 1024 * 1024:
                    return {"success": False, "code": "SCREENSHOT_TOO_LARGE", "error": "Screenshot exceeds 4 MB limit."}
                if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                    return {"success": False, "code": "INVALID_SCREENSHOT_FORMAT", "error": "Screenshot must be a valid PNG."}
                actual_sha = hashlib.sha256(png_bytes).hexdigest()
                if not hmac.compare_digest(actual_sha, shot_sha):
                    return {"success": False, "code": "SCREENSHOT_HASH_MISMATCH", "error": "Screenshot SHA-256 does not match uploaded PNG."}
                from core.records_workspace import RecordFolderService
                with tenant_scope(tid, cid):
                    rsvc = RecordFolderService(tid, company_id=cid)
                    doc = rsvc.create_document(
                        company_id=cid,
                        folder_name="Evidence",
                        record_type="evidence",
                        title=f"Browser Screenshot ({task_id})",
                        filename=f"screenshot-{task_id}.png",
                        raw_bytes=png_bytes,
                        mime="image/png",
                        metadata={
                            "action_id": task_id,
                            "hash_ref": actual_sha,
                            "node_id": nid,
                            "url": str(safe_result.get("url") or "")[:300],
                            "retention_days": days,
                            "masked_sensitive_fields": bool(safe_result.get("masked_sensitive_fields", False)),
                        },
                        created_by=f"node:{nid}",
                    )
                    record_doc_id = str((doc or {}).get("id") or (doc or {}).get("document_id") or "")
                    evidence_status = "STORED" if record_doc_id else "PARTIAL"
            except Exception as exc:
                evidence_status = "PARTIAL"
                safe_result["evidence_error"] = str(exc)[:200]
        else:
            evidence_status = "PARTIAL"
        safe_result["record_doc_id"] = record_doc_id
        safe_result["evidence_status"] = evidence_status
        safe_result["retention_days"] = days

    ev_hash = _sha256(json.dumps({"task_id": task_id, "status": new_status, "result": safe_result, "at": now}, sort_keys=True, default=str))

    with tenant_scope(tid, cid), db.get_connection() as conn:
        row = conn.execute(
            "SELECT task_id FROM coworker_node_tasks WHERE task_id = ? AND tenant_id = ? AND company_id = ? AND node_id = ?",
            (task_id, tid, cid, nid),
        ).fetchone()
        if not row:
            return {"success": False, "code": "TASK_NOT_FOUND", "error": "Task not found for this node."}
        conn.execute(
            """
            UPDATE coworker_node_tasks
            SET status = ?, result_json = ?, error_code = ?, error_message = ?,
                evidence_sha256 = ?, updated_at = ?
            WHERE task_id = ? AND tenant_id = ? AND company_id = ?
            """,
            (new_status, json.dumps(safe_result), err_code, err_msg, ev_hash, now, task_id, tid, cid),
        )
        if shot_sha:
            days = max(1, min(int(_setting("coworker_screenshot_retention_days", tid, cid, 30) or 30), 365))
            exp = now + days * 86400.0
            conn.execute("DELETE FROM coworker_node_screenshots WHERE tenant_id = ? AND company_id = ? AND expires_at < ?", (tid, cid, now))
            conn.execute(
                """
                INSERT INTO coworker_node_screenshots (
                    screenshot_id, tenant_id, company_id, node_id, task_id, url,
                    record_doc_id, content_sha256, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"shot_{uuid.uuid4().hex[:12]}", tid, cid, nid, task_id,
                    str(safe_result.get("url") or "")[:300],
                    record_doc_id[:80],
                    shot_sha[:128],
                    exp, now,
                ),
            )
        conn.commit()
    try:
        evidence_service.record_event(
            tenant_id=tid, company_id=cid,
            event_type="COWORKER_TASK_RESULT",
            payload={"task_id": task_id, "node_id": nid, "status": new_status, "result": safe_result},
        )
    except Exception:
        pass
    out = {"success": True, "task_id": task_id, "status": new_status, "evidence_sha256": ev_hash}
    if shot_sha:
        out["record_doc_id"] = record_doc_id
        out["evidence_status"] = evidence_status
    return out


def list_tasks(tenant_id: str, company_id: str, *, limit: int = 50) -> List[Dict[str, Any]]:
    ensure_coworker_node_schema()
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM coworker_node_tasks WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, company_id, max(1, min(int(limit or 50), 200))),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
        out.append(d)
    return out


def list_screenshots(tenant_id: str, company_id: str, *, limit: int = 30) -> List[Dict[str, Any]]:
    ensure_coworker_node_schema()
    now = _now()
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM coworker_node_screenshots WHERE tenant_id = ? AND company_id = ? AND expires_at >= ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, company_id, now, max(1, min(int(limit or 30), 100))),
        ).fetchall()
    return [dict(r) for r in rows]


def build_node_package_tarball() -> bytes:
    """Build downloadable tar.gz of ``coworker_node/`` cleanly in memory."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        if NODE_PKG_DIR.exists():
            for path in sorted(NODE_PKG_DIR.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    arc = f"coworker_node/{path.relative_to(NODE_PKG_DIR).as_posix()}"
                    tf.add(str(path), arcname=arc)
    return buf.getvalue()
