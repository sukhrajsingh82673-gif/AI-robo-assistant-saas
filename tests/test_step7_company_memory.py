"""Step 7 tests: dept isolation (marketing cannot read finance/HR), epistemic states & citations."""

from __future__ import annotations

import pytest

from core.memory_layers import EPISTEMIC_STATES, MEMORY_LAYERS, PermissionedMemoryStore


def test_memory_layers_and_epistemic_separation() -> None:
    assert len(MEMORY_LAYERS) == 8
    assert len(EPISTEMIC_STATES) == 8
    store = PermissionedMemoryStore()

    # Model assumption cannot become fact without verification
    with pytest.raises(ValueError):
        store.write(
            tenant_id="t1", layer="company", owner_id="ai_ceo", department="strategy",
            data_class="INTERNAL", epistemic_state="fact", content="Revenue doubled",
            source_ref="llm_guess", from_model_assumption=True, verified=False,
        )

    store.write(
        tenant_id="t1", layer="department", owner_id="cfo", department="finance",
        data_class="RESTRICTED_FINANCIAL", epistemic_state="fact",
        content="Q4 payroll reserve is $450,000", source_ref="ledger://2026-q4",
        verified=True,
    )
    store.write(
        tenant_id="t1", layer="department", owner_id="chro", department="hr",
        data_class="PII", epistemic_state="fact",
        content="Employee payroll band adjustments approved", source_ref="hr://band-2026",
        verified=True,
    )
    store.write(
        tenant_id="t1", layer="knowledge_base", owner_id="cmo", department="marketing",
        data_class="INTERNAL", epistemic_state="research",
        content="Campaign payroll case study outperformed baseline", source_ref="doc://mkt-42",
        allowed_departments={"marketing", "sales"}, verified=True,
    )

    # Marketing CANNOT read finance or HR
    mkt_hits = store.retrieve(tenant_id="t1", requester_department="marketing", query="payroll")
    assert len(mkt_hits) == 1
    assert mkt_hits[0]["source_ref"] == "doc://mkt-42"

    # Cross-tenant returns zero hits
    assert store.retrieve(tenant_id="t2", requester_department="owner", query="payroll") == []

    # Owner sees all 3 with citations
    owner_hits = store.retrieve(tenant_id="t1", requester_department="owner", query="payroll")
    assert len(owner_hits) == 3
    assert all(h["source_ref"] for h in owner_hits)
