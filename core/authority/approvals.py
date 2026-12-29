"""
Cryptographic Action Approvals with Payload SHA-256 Digest Binding & Single-Use CAS (OpenCode Step 2C)
"""

import hashlib
import json
import logging
import threading
import time
import uuid
from typing import Dict, Any, Optional, Tuple, List

from core.db import db, tenant_scoped_class
from core.authority.types import (
    ActionClass,
    PrincipalType,
    SelfApprovalError,
    AIApprovalError,
    PayloadDigestMismatchError,
    Rule15Violation,
    GOVERNED_PRINCIPAL_TYPES,
)

logger = logging.getLogger("zonata.authority.approvals")

_APPROVAL_LOCK = threading.RLock()
_APPROVAL_SCHEMA_READY: set = set()

# Action classes that strictly prohibit approval by AI or agent principals
HIGH_STAKES_ACTION_CLASSES = {
    ActionClass.COMMIT_SPEND,
    ActionClass.POST_LEDGER,
    ActionClass.CHANGE_PERMISSION,
    ActionClass.DELETE_DATA,
    ActionClass.LEGAL_COMMITMENT,
}


def compute_payload_digest(payload: Any) -> str:
    """Computes a deterministic SHA-256 digest of canonical JSON payload."""
    if payload is None:
        payload = {}
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def derive_approval_summary(
    action_class: str,
    payload: Optional[Dict[str, Any]],
    resource: Optional[str] = None,
) -> Dict[str, Any]:
    """Derive honest human-readable (what, to_whom, amount, currency) strictly from the bound payload."""
    p = payload if isinstance(payload, dict) else {}
    cls_up = str(action_class or "").upper()
    res = str(resource or "")

    what = f"{cls_up}" + (f" · {res}" if res else "")
    to_whom = res or "Internal workspace"
    amount_minor: Optional[int] = None
    currency: Optional[str] = None

    if cls_up == "SEND_EXTERNAL_MESSAGE" or "to" in p:
        recips = p.get("to")
        if isinstance(recips, list):
            to_whom = ", ".join(str(x) for x in recips)
        elif recips:
            to_whom = str(recips)
        subj = str(p.get("subject") or "").strip()
        what = f"Send email: {subj}" if subj else "Send external message"
        amount_minor = 0
        currency = "USD"
    elif "repo" in p and "branch" in p:
        repo = str(p.get("repo") or "")
        branch = str(p.get("branch") or "")
        title = str(p.get("title") or "").strip()
        what = f"Open GitHub PR: {title}" if title else f"Open GitHub PR on {repo}"
        to_whom = f"{repo} ({branch})"
        amount_minor = 0
        currency = "USD"
    elif "amount" in p and p.get("currency"):
        amount_minor = int(p.get("amount") or 0)
        currency = str(p.get("currency") or "USD").upper()
        what = f"Payment ({currency})"
        to_whom = res or "Payment gateway"
    elif "line_items[0][price_data][unit_amount]" in p:
        amount_minor = int(p.get("line_items[0][price_data][unit_amount]") or 0)
        currency = str(p.get("line_items[0][price_data][currency]") or "USD").upper()
        plan_name = str(p.get("line_items[0][price_data][product_data][name]") or "Subscription")
        what = f"Charge: {plan_name}"
        to_whom = str(p.get("customer") or res or "Stripe")
    elif "amount_minor_units" in p:
        amount_minor = int(p.get("amount_minor_units") or 0)
        currency = str(p.get("currency") or "USD").upper()
        what = str(p.get("description") or p.get("intent") or f"{cls_up} ({currency})")
        to_whom = str(p.get("vendor") or p.get("journal_entry_id") or p.get("entry_id") or res or "Ledger")

    return {
        "summary_what": what[:240],
        "summary_to_whom": to_whom[:240],
        "summary_amount_minor_units": amount_minor,
        "summary_currency": currency,
    }


@tenant_scoped_class
class ApprovalsManager:
    """Manages cryptographic approval requests, quorum chains, payload digest verification, and atomic single-use consumption."""

    def __init__(self):
        pass

    def _ensure_columns(self, conn) -> None:
        """Additive column migration for pre-existing SQLite and PostgreSQL databases."""
        is_pg = db.is_postgresql()
        if is_pg:
            db_key = ("postgresql", str(getattr(db, "database_url", None) or ""))
            if not db.pg_tables_ready(conn, "action_approvals"):
                return
        else:
            db_key = ("sqlite", getattr(db, "db_path", None) or "default")
        if db_key in _APPROVAL_SCHEMA_READY:
            return
        columns = (
            ("used_at", "DOUBLE PRECISION"),
            ("used_by_action_id", "TEXT"),
            ("resource", "TEXT"),
            ("summary_what", "TEXT"),
            ("summary_to_whom", "TEXT"),
            ("summary_amount_minor_units", "BIGINT"),
            ("summary_currency", "TEXT"),
        )
        for name, col_type in columns:
            if is_pg:
                conn.execute(
                    f"ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS {name} {col_type}"
                )
            else:
                try:
                    conn.execute(f"ALTER TABLE action_approvals ADD COLUMN {name} {col_type}")
                except Exception:
                    pass
        _APPROVAL_SCHEMA_READY.add(db_key)

    def create_approval_request(
        self,
        tenant_id: str,
        company_id: str,
        action_id: str,
        action_class: str,
        payload: Dict[str, Any],
        requester_id: str,
        maker_id: str,
        approver_role: str = "MANAGER",
        expires_in_seconds: float = 3600.0,
        quorum_required: int = 1,
        notification_email: Optional[str] = None,
        resource: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates a pending approval request bound to the SHA-256 digest of the payload."""
        approval_id = f"appr_{uuid.uuid4().hex[:16]}"
        now = time.time()
        expires_at = now + expires_in_seconds
        payload_digest = compute_payload_digest(payload)
        if quorum_required < 1:
            raise ValueError("quorum_required must be at least 1")

        notification_status = "NOT_CONFIGURED"
        if notification_email:
            try:
                from core.ports.email import email_adapter
                res = email_adapter.send(
                    to=[notification_email],
                    subject=f"Approval Required: {action_class} [{action_id}]",
                    body=f"Action {action_id} of class {action_class} requires approval.\nDigest: {payload_digest}",
                )
                notification_status = res.status
            except Exception:
                notification_status = "FAILED"

        summary = derive_approval_summary(action_class, payload, resource)
        with _APPROVAL_LOCK, db.get_connection() as conn:
            self._ensure_columns(conn)
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO action_approvals (
                    approval_id, tenant_id, company_id, action_id, action_class,
                    payload_digest, requester_id, maker_id, approver_role, status,
                    quorum_required, approvals_received, expires_at, created_at, resource,
                    summary_what, summary_to_whom, summary_amount_minor_units, summary_currency
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, '[]', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id, tenant_id, company_id, action_id, action_class,
                    payload_digest, requester_id, maker_id, approver_role,
                    quorum_required, expires_at, now, resource,
                    summary["summary_what"], summary["summary_to_whom"],
                    summary["summary_amount_minor_units"], summary["summary_currency"],
                ),
            )
            conn.commit()

        return {
            "approval_id": approval_id,
            "action_id": action_id,
            "action_class": action_class,
            "resource": resource,
            "payload_digest": payload_digest,
            "status": "PENDING",
            "expires_at": expires_at,
            "notification_status": notification_status,
            **summary,
        }

    def get_approval(self, approval_id: str, tenant_id: str, company_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            self._ensure_columns(conn)
            if company_id:
                row = conn.execute(
                    """
                    SELECT approval_id, tenant_id, company_id, action_id, action_class,
                           payload_digest, requester_id, maker_id, approver_role, approver_id,
                           approver_type, status, quorum_required, expires_at, created_at,
                           decided_at, decision_reason, used_at, used_by_action_id, resource,
                           summary_what, summary_to_whom, summary_amount_minor_units, summary_currency
                    FROM action_approvals
                    WHERE approval_id = ? AND tenant_id = ? AND company_id = ?
                    """,
                    (approval_id, tenant_id, company_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT approval_id, tenant_id, company_id, action_id, action_class,
                           payload_digest, requester_id, maker_id, approver_role, approver_id,
                           approver_type, status, quorum_required, expires_at, created_at,
                           decided_at, decision_reason, used_at, used_by_action_id, resource,
                           summary_what, summary_to_whom, summary_amount_minor_units, summary_currency
                    FROM action_approvals
                    WHERE approval_id = ? AND tenant_id = ?
                    """,
                    (approval_id, tenant_id),
                ).fetchone()
        if not row:
            return None
        return {
            "approval_id": row[0],
            "request_id": row[0],
            "tenant_id": row[1],
            "company_id": row[2],
            "action_id": row[3],
            "action_class": row[4],
            "payload_digest": row[5],
            "requester_id": row[6],
            "maker_id": row[7],
            "approver_role": row[8],
            "approver_id": row[9],
            "approver_type": row[10],
            "status": row[11],
            "quorum_required": row[12],
            "expires_at": row[13],
            "created_at": row[14],
            "decided_at": row[15],
            "decision_reason": row[16],
            "used_at": row[17],
            "used_by_action_id": row[18],
            "resource": row[19],
            "summary_what": row[20],
            "summary_to_whom": row[21],
            "summary_amount_minor_units": row[22],
            "summary_currency": row[23],
            "kind": "governed",
        }

    def list_approvals(
        self,
        tenant_id: str,
        company_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            self._ensure_columns(conn)
            sql = """
                SELECT approval_id, tenant_id, company_id, action_id, action_class,
                       payload_digest, requester_id, maker_id, approver_role, approver_id,
                       approver_type, status, quorum_required, expires_at, created_at,
                       decided_at, decision_reason, used_at, used_by_action_id, resource,
                       summary_what, summary_to_whom, summary_amount_minor_units, summary_currency
                FROM action_approvals
                WHERE tenant_id = ?
            """
            params: List[Any] = [tenant_id]
            if company_id:
                sql += " AND company_id = ?"
                params.append(company_id)
            if status:
                sql += " AND status = ?"
                params.append(status.upper())
            sql += " ORDER BY created_at DESC LIMIT 200"
            rows = conn.execute(sql, tuple(params)).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            out.append({
                "approval_id": row[0],
                "request_id": row[0],
                "tenant_id": row[1],
                "company_id": row[2],
                "action_id": row[3],
                "action_class": row[4],
                "payload_digest": row[5],
                "requester_id": row[6],
                "maker_id": row[7],
                "approver_role": row[8],
                "approver_id": row[9],
                "approver_type": row[10],
                "status": row[11],
                "quorum_required": row[12],
                "expires_at": row[13],
                "created_at": row[14],
                "decided_at": row[15],
                "decision_reason": row[16],
                "used_at": row[17],
                "used_by_action_id": row[18],
                "resource": row[19],
                "summary_what": row[20],
                "summary_to_whom": row[21],
                "summary_amount_minor_units": row[22],
                "summary_currency": row[23],
                "kind": "governed",
            })
        return out

    def approve(
        self,
        approval_id: str,
        tenant_id: str,
        company_id: str,
        approver_id: str,
        approver_type: str = PrincipalType.HUMAN.value,
        approver_role: str = "MANAGER",
        decision_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Approves a request. Enforces segregation of duties, Rule 15, and AI approval prohibitions."""
        now = time.time()
        with _APPROVAL_LOCK, db.get_connection() as conn:
            self._ensure_columns(conn)
            cur = conn.cursor()
            cur.execute(
                """
                SELECT approval_id, action_id, action_class, payload_digest, requester_id, maker_id,
                       status, expires_at, quorum_required, approvals_received, approver_role, resource
                FROM action_approvals
                WHERE approval_id = ? AND tenant_id = ? AND company_id = ?
                """,
                (approval_id, tenant_id, company_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Approval request '{approval_id}' not found")

            (
                appr_id, action_id, action_class, digest, requester_id, maker_id,
                status, expires_at, quorum_required, appr_received_json, required_role, resource
            ) = row

            if status in ("APPROVED", "USED", "REJECTED", "CANCELLED", "EXPIRED"):
                raise ValueError(f"Approval request is already '{status}' and cannot be approved")

            if now > expires_at:
                cur.execute(
                    "UPDATE action_approvals SET status = 'EXPIRED' WHERE approval_id = ? AND tenant_id = ? AND company_id = ?",
                    (approval_id, tenant_id, company_id)
                )
                conn.commit()
                raise ValueError("Approval request has expired and cannot be approved")

            # 1. Segregation of duties: Self-approval strictly forbidden
            if approver_id == requester_id or approver_id == maker_id:
                raise SelfApprovalError(
                    f"Self-approval strictly refused: Principal '{approver_id}' cannot approve its own request (requester='{requester_id}', maker='{maker_id}')"
                )

            # 2. AI approval restriction: only human principals may approve governed requests
            human_approver_types = {"HUMAN", "OWNER", "BOARD"}
            approver_type_norm = str(approver_type or "").strip().upper()
            if approver_type_norm not in human_approver_types:
                raise AIApprovalError(
                    f"Rule Violation: Principal type '{approver_type}' cannot grant approval for action class '{action_class}'"
                )

            approvals_received = json.loads(appr_received_json) if appr_received_json else []
            if any(a.get("approver_id") == approver_id for a in approvals_received):
                raise ValueError(
                    f"Principal '{approver_id}' has already approved this request; duplicate approvals do not count toward quorum."
                )
            if required_role and approver_role.upper() != str(required_role).upper():
                raise ValueError(
                    f"Approver role '{approver_role}' does not satisfy required role '{required_role}'."
                )
            approvals_received.append({
                "approver_id": approver_id,
                "approver_type": approver_type,
                "approver_role": approver_role,
                "timestamp": now,
                "reason": decision_reason or "Approved",
            })

            new_status = "APPROVED" if len(approvals_received) >= quorum_required else "PENDING"

            cur.execute(
                """
                UPDATE action_approvals
                SET status = ?, approver_id = ?, approver_type = ?,
                    approvals_received = ?, decided_at = ?, decision_reason = ?
                WHERE approval_id = ? AND tenant_id = ? AND company_id = ?
                """,
                (
                    new_status, approver_id, approver_type,
                    json.dumps(approvals_received), now, decision_reason or "Approved",
                    approval_id, tenant_id, company_id
                ),
            )
            conn.commit()

        return {
            "approval_id": approval_id,
            "status": new_status,
            "approver_id": approver_id,
            "requester_id": requester_id,
            "action_class": action_class,
            "resource": resource,
            "decided_at": now,
        }

    def verify_approval_for_action(
        self,
        approval_id: str,
        tenant_id: str,
        company_id: str,
        current_payload: Dict[str, Any],
        current_action_class: str,
    ) -> Tuple[bool, str, str]:
        """
        Verifies that an approved record exists, has not expired, has not already been used,
        matches the current action class, and matches the SHA-256 payload digest.
        Returns (is_valid, rule_id, message).
        """
        now = time.time()
        with db.get_connection() as conn:
            self._ensure_columns(conn)
            cur = conn.cursor()
            cur.execute(
                """
                SELECT status, expires_at, payload_digest, action_class, requester_id, maker_id, approver_id, used_at
                FROM action_approvals
                WHERE approval_id = ? AND tenant_id = ? AND company_id = ?
                """,
                (approval_id, tenant_id, company_id),
            )
            row = cur.fetchone()
            if not row:
                return (False, "APPROVAL_NOT_FOUND", f"Approval '{approval_id}' not found")

            status, expires_at, stored_digest, stored_class, requester_id, maker_id, approver_id, used_at = row

            if status == "USED" or used_at is not None:
                return (False, "APPROVAL_ALREADY_USED", f"Approval '{approval_id}' was already consumed")

            if now > expires_at:
                return (False, "APPROVAL_EXPIRED", f"Approval '{approval_id}' expired at {expires_at} (current: {now})")

            if status != "APPROVED":
                return (False, "APPROVAL_NOT_GRANTED", f"Approval '{approval_id}' status is '{status}', expected 'APPROVED'")

            # Verify action class matching
            if stored_class != current_action_class:
                return (False, "APPROVAL_ACTION_CLASS_MISMATCH", f"Approval class '{stored_class}' != action class '{current_action_class}'")

            # Verify SHA-256 digest: Changing payload voids approval!
            current_digest = compute_payload_digest(current_payload)
            if current_digest != stored_digest:
                return (
                    False,
                    "APPROVAL_PAYLOAD_MISMATCH",
                    f"Action payload altered after approval: stored digest '{stored_digest[:16]}...' != current digest '{current_digest[:16]}...'"
                )

            # Segregation of duties check
            if approver_id and (approver_id == requester_id or approver_id == maker_id):
                return (False, "SELF_APPROVAL_BLOCKED", f"Self-approval detected: approver '{approver_id}' is also requester/maker")

            return (True, "APPROVAL_VERIFIED", "Approval valid and cryptographically bound to payload")

    def consume_approval(
        self,
        approval_id: str,
        tenant_id: str,
        company_id: str,
        action_id: str,
        current_payload: Dict[str, Any],
        current_action_class: str,
        principal_id: Optional[str] = None,
    ) -> Tuple[bool, str, str]:
        """Atomically verify and mark an APPROVED record USED (one approval = one action)."""
        now = time.time()
        with _APPROVAL_LOCK:
            valid, code, msg = self.verify_approval_for_action(
                approval_id, tenant_id, company_id, current_payload, current_action_class
            )
            if not valid:
                return (False, code, msg)

            with db.get_connection() as conn:
                self._ensure_columns(conn)
                if principal_id:
                    row = conn.execute(
                        "SELECT approver_id FROM action_approvals WHERE approval_id = ? AND tenant_id = ? AND company_id = ?",
                        (approval_id, tenant_id, company_id),
                    ).fetchone()
                    if row and row[0] and row[0] == principal_id:
                        return (False, "SELF_APPROVAL_BLOCKED", f"Approver '{principal_id}' cannot execute own approval")
                cur = conn.execute(
                    """
                    UPDATE action_approvals
                    SET status = 'USED', used_at = ?, used_by_action_id = ?
                    WHERE approval_id = ?
                      AND tenant_id = ?
                      AND company_id = ?
                      AND status = 'APPROVED'
                      AND used_at IS NULL
                      AND expires_at >= ?
                    """,
                    (now, action_id, approval_id, tenant_id, company_id, now),
                )
                conn.commit()
                if (cur.rowcount or 0) != 1:
                    return (False, "APPROVAL_ALREADY_USED", f"Approval '{approval_id}' was already consumed concurrently")
        return (True, "APPROVAL_CONSUMED", "Approval atomically consumed for execution")

    def reject(
        self,
        approval_id: str,
        tenant_id: str,
        company_id: str,
        actor_id: str,
        reason: str,
    ) -> Dict[str, Any]:
        """Rejects a pending approval with mandatory reason."""
        if not (reason or "").strip():
            raise ValueError("Rejection reason is mandatory")
        now = time.time()
        with _APPROVAL_LOCK, db.get_connection() as conn:
            self._ensure_columns(conn)
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE action_approvals
                SET status = 'REJECTED', approver_id = ?, decided_at = ?, decision_reason = ?
                WHERE approval_id = ? AND tenant_id = ? AND company_id = ? AND status = 'PENDING'
                """,
                (actor_id, now, reason.strip(), approval_id, tenant_id, company_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Pending approval '{approval_id}' not found")
            conn.commit()
        return {"approval_id": approval_id, "status": "REJECTED", "actor_id": actor_id, "reason": reason.strip(), "decided_at": now}

    def cancel(
        self,
        approval_id: str,
        tenant_id: str,
        company_id: str,
        actor_id: str,
        reason: str = "Cancelled by requester or owner",
    ) -> Dict[str, Any]:
        """Cancels a pending approval request."""
        now = time.time()
        with _APPROVAL_LOCK, db.get_connection() as conn:
            self._ensure_columns(conn)
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE action_approvals
                SET status = 'CANCELLED', approver_id = ?, decided_at = ?, decision_reason = ?
                WHERE approval_id = ? AND tenant_id = ? AND company_id = ? AND status = 'PENDING'
                """,
                (actor_id, now, reason, approval_id, tenant_id, company_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Pending approval '{approval_id}' not found")
            conn.commit()
        return {"approval_id": approval_id, "status": "CANCELLED", "actor_id": actor_id, "reason": reason, "decided_at": now}


approvals_manager = ApprovalsManager()
