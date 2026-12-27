"""ZONATA Steps 16–20 — Industry Tier Gate, Hybrid Safe-State, Tenant Closure,
Technology Evolution Registry & Release Gate (G0–G13) Evaluator.

Invariants:
- Industry packs never display a higher tier (T0–T4) than their verified evidence supports.
- Hybrid disconnect enters SAFE_STATE: blocks fresh-authorization actions, preserves data/evidence.
- Tenant closure deletes tenant data and explicitly records legally retained audit evidence.
- Technology evolution proposals NEVER auto-install; require owner approval & support rollback.
- Release gates G0–G13 NEVER pass on LOCAL or MOCKED evidence alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

# Step 16: Industry pack tier truth gate (T0..T4)
TIER_ORDER = ("T0", "T1", "T2", "T3", "T4")
PRIORITY_SECTORS = ("saas", "manufacturing", "hospitality", "healthcare", "fintech", "retail", "logistics")


def verified_pack_tier(
    *,
    listed: bool,
    has_templates: bool,
    implemented: bool,
    e2e_integrations_passed: bool,
    real_customer_compliance_validated: bool,
) -> str:
    if real_customer_compliance_validated and e2e_integrations_passed:
        return "T4"
    if e2e_integrations_passed and implemented:
        return "T3"
    if implemented and has_templates:
        return "T2"
    if has_templates:
        return "T1"
    return "T0" if listed else "T0"


# Step 17: Hybrid control-link disconnect safe-state controller
@dataclass
class HybridNodeState:
    node_id: str
    control_link_up: bool = True
    mode: str = "CONNECTED"  # CONNECTED | SAFE_STATE
    preserved_evidence_ids: List[str] = field(default_factory=list)

    def disconnect(self) -> None:
        self.control_link_up = False
        self.mode = "SAFE_STATE"

    def reconnect(self) -> None:
        self.control_link_up = True
        self.mode = "CONNECTED"

    def can_execute(self, *, requires_fresh_auth: bool) -> Tuple[bool, str]:
        if not self.control_link_up and requires_fresh_auth:
            return False, "SAFE_STATE_CONTROL_LINK_DOWN"
        return True, "ALLOWED"


# Step 18: Tenant closure & verified deletion report
def close_tenant_records(
    *,
    tenant_id: str,
    mutable_keys: Set[str],
    retained_legal_evidence_keys: Set[str],
) -> Dict[str, object]:
    deleted = sorted(k for k in mutable_keys if k not in retained_legal_evidence_keys)
    retained = sorted(k for k in retained_legal_evidence_keys)
    return {
        "tenant_id": tenant_id,
        "deleted_count": len(deleted),
        "deleted_keys": deleted,
        "retained_for_legal_audit": retained,
        "reason": "Mutable tenant data purged; immutable audit ledger retained per legal hold.",
    }


# Step 19: Technology evolution registry (never auto-installs!)
@dataclass
class TechProposal:
    name: str
    version: str
    licence: str
    rollback_version: Optional[str] = None
    owner_approved: bool = False
    installed: bool = False


class TechEvolutionRegistry:
    def __init__(self) -> None:
        self._active: Dict[str, TechProposal] = {}

    def install(self, proposal: TechProposal) -> TechProposal:
        if not proposal.owner_approved:
            raise PermissionError(f"Evolution proposal '{proposal.name}@{proposal.version}' cannot auto-install without owner approval.")
        prev = self._active.get(proposal.name)
        if prev:
            proposal.rollback_version = prev.version
        proposal.installed = True
        self._active[proposal.name] = proposal
        return proposal

    def rollback(self, name: str) -> str:
        cur = self._active.get(name)
        if not cur or not cur.rollback_version:
            raise ValueError(f"No rollback version recorded for '{name}'")
        restored = cur.rollback_version
        cur.rollback_version, cur.version = cur.version, restored
        return restored


# Step 20: G0–G13 qualification gate evaluator
NON_QUALIFYING_EVIDENCE = frozenset({"LOCAL", "MOCKED", "NONE", ""})
REQUIRED_GATES = tuple(f"G{i}" for i in range(14))


def evaluate_release_gates(gate_evidence_levels: Dict[str, str]) -> Dict[str, str]:
    results: Dict[str, str] = {}
    for g in REQUIRED_GATES:
        lvl = (gate_evidence_levels.get(g) or "").upper().strip()
        if lvl in NON_QUALIFYING_EVIDENCE:
            results[g] = "NOT_PASSED"
        elif lvl in ("SANDBOX", "STAGING", "PILOT", "PRODUCTION"):
            results[g] = "PASSED"
        else:
            results[g] = "NOT_PASSED"
    return results
