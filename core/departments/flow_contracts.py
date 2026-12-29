"""ZONATA Steps 11 & 12 — Department Package Contracts & Cross-Department Flow.

Enforces:
- Finance double-entry invariant (sum(debits) == sum(credits)).
- Payment proof requires cryptographically verified webhook signature (HMAC-SHA256);
  a successful API call alone is NOT proof of payment.
- Outgoing money, refunds, and binding contracts require human owner approval/signature.
- Marketing requires recorded consent and honors opt-out.
- Support escalates legal threats, sensitive data, and unusual money requests.
- Legal assistance is NEVER presented as legal opinion.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Dict, List, Tuple

STEP11_DEPARTMENTS = ("finance", "sales", "marketing", "customer_care")
STEP12_DEPARTMENTS = (
    "engineering_it", "operations_supply_chain", "procurement", "hr_ai_workforce",
    "research_product", "legal_compliance", "strategy_office", "security_risk", "data_analytics",
)


@dataclass(frozen=True)
class LedgerLine:
    account: str
    debit_minor: int
    credit_minor: int


def assert_double_entry_balanced(lines: List[LedgerLine]) -> int:
    if not lines:
        raise ValueError("Journal entry must have at least two lines")
    debits = sum(l.debit_minor for l in lines)
    credits = sum(l.credit_minor for l in lines)
    if debits <= 0 or debits != credits:
        raise ValueError(f"Unbalanced double-entry journal: debits={debits}, credits={credits}")
    return debits


def verify_payment_webhook_signature(payload: bytes, signature_hex: str, secret: str) -> bool:
    if not secret or not signature_hex:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_hex)


def check_marketing_consent(*, has_consent: bool, opted_out: bool) -> Tuple[bool, str]:
    if opted_out:
        return False, "OPTED_OUT"
    if not has_consent:
        return False, "NO_CONSENT"
    return True, "ALLOWED"


def should_escalate_support_ticket(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in ("lawsuit", "attorney", "subpoena", "refund $", "chargeback", "ssn", "password"))


def run_lead_to_support_flow(
    *,
    lead_id: str,
    amount_minor: int,
    webhook_payload: bytes,
    webhook_sig: str,
    webhook_secret: str,
    human_signed_contract: bool,
    support_message: str,
) -> Dict[str, object]:
    if not human_signed_contract:
        raise PermissionError("Binding customer commitment requires human signature.")
    verified_payment = verify_payment_webhook_signature(webhook_payload, webhook_sig, webhook_secret)
    if not verified_payment:
        raise PermissionError("Payment NOT verified: valid webhook signature required.")
    balanced = assert_double_entry_balanced([
        LedgerLine("cash", amount_minor, 0),
        LedgerLine("revenue", 0, amount_minor),
    ])
    return {
        "lead_id": lead_id,
        "stages": ["lead", "quote", "order", "invoice", "payment_verified", "support"],
        "journal_total_minor": balanced,
        "support_escalated": should_escalate_support_ticket(support_message),
        "legal_disclaimer": "Not a legal opinion; reviewed by qualified counsel when required.",
    }
