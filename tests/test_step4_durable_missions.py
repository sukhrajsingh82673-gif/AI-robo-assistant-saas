"""Step 4 tests: ADR presence, 10 failure classes, CAS leases & 5-point crash/wait resume."""

from __future__ import annotations

import pathlib
import time

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_temporal_vs_dbos_adr_exists_and_awaits_owner() -> None:
    adr = (REPO_ROOT / "docs" / "adr" / "ADR_0058_WORKFLOW_ENGINE_TEMPORAL_VS_DBOS.md").read_text(encoding="utf-8")
    assert "Temporal" in adr and "DBOS" in adr
    assert "OWNER DECISION REQUIRED" in adr
    assert "WorkflowEnginePort" in adr


def test_ten_failure_classes_defined() -> None:
    from core.work.missions import FailureClass

    expected = {
        "transient", "permanent", "business_rejection", "policy_denial",
        "approval_wait", "provider_outage", "worker_crash",
        "expired_credential", "data_conflict", "security",
    }
    assert {f.value for f in FailureClass} == expected


def test_cas_lease_and_five_point_worker_crash_plus_approval_wait_zero_duplicates() -> None:
    from core.work.missions import DurableMissionCoordinator, FailureClass

    coord = DurableMissionCoordinator()
    m = coord.create_mission(
        tenant_id="t1", objective="Launch site", requester_id="owner_1", owner_id="owner_1",
        budget_minor=50000,
    )
    t0 = time.time()
    l1 = coord.acquire_lease(m.mission_id, tenant_id="t1", holder_id="worker_a", ttl_seconds=30.0, now=t0)
    assert l1 is not None and l1.version == 1
    # Competing worker cannot steal active lease
    assert coord.acquire_lease(m.mission_id, tenant_id="t1", holder_id="worker_b", ttl_seconds=30.0, now=t0 + 10) is None
    # Cross-tenant cannot lease
    assert coord.acquire_lease(m.mission_id, tenant_id="t2", holder_id="worker_b", ttl_seconds=30.0, now=t0 + 100) is None
    # After TTL expires (or worker dies), worker_b takes over cleanly
    l2 = coord.acquire_lease(m.mission_id, tenant_id="t1", holder_id="worker_b", ttl_seconds=30.0, now=t0 + 60)
    assert l2 is not None and l2.version == 2

    external_effects = {"s1": 0, "s2": 0, "s3": 0, "s4": 0, "s5": 0}
    steps = ["s1", "s2", "s3", "s4", "s5"]

    def run_mission_from_start(crash_after: str | None = None, wait_days: int = 0) -> None:
        if wait_days:
            # Time-skip multi-day approval wait
            m.execution_state = "WAITING_APPROVAL"
            m.failure_class = FailureClass.APPROVAL_WAIT
            _ = coord.acquire_lease(m.mission_id, tenant_id="t1", holder_id="worker_resumed", ttl_seconds=30.0, now=t0 + wait_days * 86400)
            m.execution_state = "RUNNING"
        for s in steps:
            def _do(step_name: str = s) -> dict:
                external_effects[step_name] += 1
                return {"step": step_name, "ok": True}
            coord.execute_step_idempotent(
                m.mission_id, tenant_id="t1", step_key=s,
                idempotency_key=f"{m.mission_id}:{s}", effect_fn=_do,
            )
            if crash_after == s:
                raise RuntimeError(f"Simulated worker crash after {s}")

    # Simulate worker crash after EVERY one of the 5 steps + a 5-day approval wait
    for idx, pt in enumerate(steps):
        try:
            run_mission_from_start(crash_after=pt, wait_days=5 if idx == 2 else 0)
        except RuntimeError:
            pass
    # Final recovery run completes
    run_mission_from_start(crash_after=None, wait_days=5)
    assert external_effects == {"s1": 1, "s2": 1, "s3": 1, "s4": 1, "s5": 1}
