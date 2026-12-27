"""Step 10 tests: nothing purchased/published without approval, no raw passwords, launch gate."""

from __future__ import annotations

import pytest

from core.company_setup.from_zero_gate import (
    COMPANY_LIFECYCLE,
    LAUNCH_READINESS_CHECKS,
    ProvisioningItem,
    PublishingAction,
    evaluate_launch_readiness,
    execute_provisioning,
    execute_publish,
)


def test_company_from_zero_approval_and_password_guards() -> None:
    assert len(COMPANY_LIFECYCLE) == 8

    # Raw passwords refused
    with pytest.raises(PermissionError, match="raw passwords"):
        execute_provisioning(ProvisioningItem("email", "mail", "raw_password", 0.0, owner_approved=True))

    # Paid provisioning refused without owner approval
    with pytest.raises(PermissionError, match="owner approval"):
        execute_provisioning(ProvisioningItem("hosting", "infra", "oauth", 25.0, owner_approved=False))
    assert execute_provisioning(ProvisioningItem("hosting", "infra", "oauth", 25.0, owner_approved=True)).purchased is True

    # Publishing refused without owner approval
    with pytest.raises(PermissionError, match="owner approval"):
        execute_publish(PublishingAction("linkedin", "post_1", paid_promotion=False, owner_approved=False))
    assert execute_publish(PublishingAction("linkedin", "post_1", paid_promotion=False, owner_approved=True)).published is True

    # Launch readiness fails closed when any check missing
    all_ok = {k: True for k in LAUNCH_READINESS_CHECKS}
    assert evaluate_launch_readiness(all_ok) == []
    all_ok["emergency_stop_tested"] = False
    assert evaluate_launch_readiness(all_ok) == ["emergency_stop_tested"]
