"""ZONATA Step 7 — 8-Layer Permission-Aware Company Memory & Epistemic States.

Layers: company, department, employee, mission, customer, knowledge_base,
        operational, model_agent_behaviour.
Epistemic states (never conflated): fact, research, assumption, forecast,
        recommendation, decision, action, outcome.
Invariants:
- A marketing agent cannot read finance or HR memory.
- Cross-tenant reads always return zero hits.
- Model assumptions cannot be promoted to ``fact`` without verification.
- Every retrieved item returns a ``source_ref`` citation.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

MEMORY_LAYERS = frozenset({
    "company", "department", "employee", "mission",
    "customer", "knowledge_base", "operational", "model_agent_behaviour",
})

EPISTEMIC_STATES = frozenset({
    "fact", "research", "assumption", "forecast",
    "recommendation", "decision", "action", "outcome",
})


@dataclass
class GovernedMemoryItem:
    record_id: str
    tenant_id: str
    layer: str
    owner_id: str
    department: str
    data_class: str
    epistemic_state: str
    content: str
    source_ref: str
    allowed_departments: Set[str]
    verified: bool = False
    version: int = 1
    retention_days: int = 365
    created_at: float = field(default_factory=time.time)


class PermissionedMemoryStore:
    """In-process permission-aware memory store enforcing layer, dept & epistemic rules."""

    def __init__(self) -> None:
        self._items: Dict[str, GovernedMemoryItem] = {}

    def write(
        self,
        *,
        tenant_id: str,
        layer: str,
        owner_id: str,
        department: str,
        data_class: str,
        epistemic_state: str,
        content: str,
        source_ref: str,
        allowed_departments: Optional[Set[str]] = None,
        verified: bool = False,
        from_model_assumption: bool = False,
    ) -> GovernedMemoryItem:
        if layer not in MEMORY_LAYERS:
            raise ValueError(f"Unknown memory layer '{layer}'")
        if epistemic_state not in EPISTEMIC_STATES:
            raise ValueError(f"Unknown epistemic state '{epistemic_state}'")
        if epistemic_state == "fact" and from_model_assumption and not verified:
            raise ValueError("Model assumptions cannot be stored as 'fact' without independent verification.")
        if not source_ref.strip():
            raise ValueError("source_ref citation is mandatory for every memory record")

        item = GovernedMemoryItem(
            record_id=f"mem_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            layer=layer,
            owner_id=owner_id,
            department=department.lower(),
            data_class=data_class,
            epistemic_state=epistemic_state,
            content=content,
            source_ref=source_ref,
            allowed_departments={d.lower() for d in (allowed_departments or {department})},
            verified=verified,
        )
        self._items[item.record_id] = item
        return item

    def retrieve(
        self,
        *,
        tenant_id: str,
        requester_department: str,
        query: str,
        layers: Optional[Set[str]] = None,
    ) -> List[Dict[str, str]]:
        dept = requester_department.lower()
        q = query.lower().strip()
        hits: List[Dict[str, str]] = []
        for item in self._items.values():
            if item.tenant_id != tenant_id:
                continue
            if layers and item.layer not in layers:
                continue
            if dept != "owner" and dept not in item.allowed_departments and "*" not in item.allowed_departments:
                continue
            if q and q not in item.content.lower():
                continue
            hits.append({
                "record_id": item.record_id,
                "layer": item.layer,
                "epistemic_state": item.epistemic_state,
                "content": item.content,
                "source_ref": item.source_ref,
                "verified": str(item.verified).lower(),
            })
        return hits

    def delete(self, record_id: str, *, tenant_id: str) -> bool:
        item = self._items.get(record_id)
        if not item or item.tenant_id != tenant_id:
            return False
        del self._items[record_id]
        return True
