"""ZONATA Step 10 — Company-From-Zero Blueprint, Provisioning & Launch Readiness Gate.

Invariants:
- 8-stage lifecycle: registration -> discovery -> architecture -> infrastructure
  -> workforce -> launch -> operations -> evolution.
- Never ask for or store raw passwords during provisioning (OAuth/delegated only).
- Nothing purchased or published without explicit human owner approval.
- Existing companies connect existing tools instead of forced replacement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

COMPANY_LIFECYCLE = (
    "registration", "discovery", "architecture", "infrastructure",
    "workforce", "launch", "operations", "evolution",
)

INTERVIEW_SECTIONS = ("identity", "model", "goals", "resources", "preferences")

LAUNCH_READINESS_CHECKS = (
    "owner_verified", "profile_complete", "infrastructure_ready", "security_configured",
    "database_and_backup", "models_configured", "integrations_verified",
    "finance_approvals", "organization_ready", "workflows_ready",
    "emergency_stop_tested", "owner_acceptance",
)


@dataclass
class ProvisioningItem:
    item_id: str
    category: str
    auth_method: str  # "oauth" | "delegated_api" | "existing_link"
    estimated_monthly_usd: float
    owner_approved: bool = False
    purchased: bool = False


@dataclass
class PublishingAction:
    channel: str
    content_ref: str
    paid_promotion: bool
    owner_approved: bool = False
    published: bool = False


def execute_provisioning(item: ProvisioningItem) -> ProvisioningItem:
    if item.auth_method == "raw_password":
        raise PermissionError("Never request or accept raw passwords; use OAuth or delegated access.")
    if item.estimated_monthly_usd > 0 and not item.owner_approved:
        raise PermissionError(f"Provisioning '{item.item_id}' costs ${item.estimated_monthly_usd:.2f}/mo and requires owner approval.")
    item.purchased = True
    return item


def execute_publish(action: PublishingAction) -> PublishingAction:
    if not action.owner_approved:
        raise PermissionError(f"Publishing to '{action.channel}' requires explicit human owner approval.")
    action.published = True
    return action


def evaluate_launch_readiness(checks: Dict[str, bool]) -> List[str]:
    return [c for c in LAUNCH_READINESS_CHECKS if not checks.get(c, False)]
