"""Steps 11 & 12 tests: double-entry, verified payment webhook, consent, escalation & full flow."""

from __future__ import annotations

import hashlib
import hmac
import pytest

from core.departments.flow_contracts import (
    STEP11_DEPARTMENTS,
    STEP12_DEPARTMENTS,
    LedgerLine,
    assert_double_entry_balanced,
    check_marketing_consent,
    run_lead_to_support_flow,
)


def test_cross_department_lead_to_support_and_invariants() -> None:
    assert len(STEP11_DEPARTMENTS) == 4 and len(STEP12_DEPARTMENTS) == 9

    with pytest.raises(ValueError, match="Unbalanced"):
        assert_double_entry_balanced([LedgerLine("cash", 100, 0), LedgerLine("rev", 0, 99)])

    assert check_marketing_consent(has_consent=True, opted_out=True) == (False, "OPTED_OUT")
    assert check_marketing_consent(has_consent=False, opted_out=False) == (False, "NO_CONSENT")
    assert check_marketing_consent(has_consent=True, opted_out=False) == (True, "ALLOWED")

    payload = b'{"invoice":"inv_1","paid_minor":5000}'
    secret = "whsec_test_only"
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()

    with pytest.raises(PermissionError, match="human signature"):
        run_lead_to_support_flow(
            lead_id="L1", amount_minor=5000, webhook_payload=payload,
            webhook_sig=sig, webhook_secret=secret, human_signed_contract=False, support_message="ok",
        )
    with pytest.raises(PermissionError, match="webhook signature"):
        run_lead_to_support_flow(
            lead_id="L1", amount_minor=5000, webhook_payload=payload,
            webhook_sig="bad", webhook_secret=secret, human_signed_contract=True, support_message="ok",
        )

    out = run_lead_to_support_flow(
        lead_id="L1", amount_minor=5000, webhook_payload=payload,
        webhook_sig=sig, webhook_secret=secret, human_signed_contract=True,
        support_message="My attorney will send a subpoena",
    )
    assert out["journal_total_minor"] == 5000
    assert out["support_escalated"] is True
    assert "Not a legal opinion" in str(out["legal_disclaimer"])
