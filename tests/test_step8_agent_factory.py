"""Step 8 tests: Agent Factory reuse, SoD cert, permission fence, revoke, rollback & scores."""

from __future__ import annotations

import time
import pytest

from agent_factory.lifecycle_engine import (
    TASK_SCORE_DIMENSIONS,
    AgentFactoryLifecycle,
    AgentManifest,
)


def test_agent_factory_blocks_extra_permission_and_revoked_execution() -> None:
    fac = AgentFactoryLifecycle()
    m = AgentManifest(
        agent_id="agt_mkt_1", tenant_id="t1", purpose="Draft posts", department="marketing",
        version="v2", rollback_version="v1", runtime="google_adk",
        allowed_tools={"cms_draft"}, allowed_permissions={"content:draft"},
        data_class="INTERNAL", cost_limit_usd=25.0,
    )
    fac.register(m)
    assert fac.find_reusable(tenant_id="t1", department="marketing", required_tools={"cms_draft"}) is m

    # Builder cannot self-certify
    with pytest.raises(PermissionError):
        fac.certify("agt_mkt_1", tenant_id="t1", independent_tester="b1", builder_id="b1")
    fac.certify("agt_mkt_1", tenant_id="t1", ttl_seconds=60.0, independent_tester="qa_1", builder_id="dev_1")

    # Non-owner cannot approve deployment
    with pytest.raises(PermissionError):
        fac.approve_and_deploy("agt_mkt_1", tenant_id="t1", approver_id="ai_ceo", is_human_owner=False)
    fac.approve_and_deploy("agt_mkt_1", tenant_id="t1", approver_id="owner_1", is_human_owner=True)

    assert fac.authorize_action("agt_mkt_1", tenant_id="t1", permission="content:draft", tool="cms_draft") == (True, "ALLOWED")
    # Extra permission denied
    assert fac.authorize_action("agt_mkt_1", tenant_id="t1", permission="finance:wire", tool="cms_draft") == (False, "PERMISSION_DENIED")
    # Expired certification denied
    assert fac.authorize_action("agt_mkt_1", tenant_id="t1", permission="content:draft", tool="cms_draft", now=time.time() + 120) == (False, "CERTIFICATION_EXPIRED")
    # Revoked agent denied
    fac.revoke("agt_mkt_1", tenant_id="t1")
    assert fac.authorize_action("agt_mkt_1", tenant_id="t1", permission="content:draft", tool="cms_draft") == (False, "AGENT_REVOKED_OR_SUSPENDED")

    # Rollback works
    rolled = fac.rollback("agt_mkt_1", tenant_id="t1")
    assert rolled.version == "v1" and rolled.rollback_version == "v2"


def test_task_score_and_configurable_company_score() -> None:
    scores = {d: 0.8 for d in TASK_SCORE_DIMENSIONS}
    assert AgentFactoryLifecycle.score_task(scores) == 0.8
    assert AgentFactoryLifecycle.company_score(1.0, 0.5, 0.5, 1.0) == 0.75
    assert AgentFactoryLifecycle.company_score(1.0, 0.0, 0.0, 0.0, weights=(0.5, 0.2, 0.2, 0.1)) == 0.5
