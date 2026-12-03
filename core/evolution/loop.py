"""Phase 6 self-improvement loop.

Consumes a stream of recorded failures, routes each through the governed
release manager (proposal -> audits -> dual control) and refuses anything that
would touch evaluation, gates, authority or the loop itself. The loop never
activates a release; only two humans can.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.evolution.release_manager import (
    ForbiddenSelfModificationError,
    ReleaseManager,
)
from core.evolution.safety import EvolutionSuspendedError


class SelfImprovementLoop:
    def __init__(
        self,
        manager: Optional[ReleaseManager] = None,
        tenant_id: str = "tnt_primary",
        proposer_agent_id: str = "agent:self_improvement",
    ):
        self.manager = manager or ReleaseManager()
        self.tenant_id = tenant_id
        self.proposer_agent_id = proposer_agent_id

    def process_failure(self, failure: Dict[str, Any], company_id: Optional[str] = None) -> Dict[str, Any]:
        failure_id = failure.get("failure_id")
        try:
            result = self.manager.propose_from_failure(
                self.tenant_id, self.proposer_agent_id, failure, company_id=company_id
            )
            return {**result, "failure_id": failure_id, "loop_status": "PROPOSED"}
        except ForbiddenSelfModificationError as exc:
            return {"failure_id": failure_id, "loop_status": "REFUSED", "reason": str(exc)}

    def process_failures(self, failures: List[Dict[str, Any]], company_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Processes a batch. Suspension propagates; forbidden targets are refused."""
        return [self.process_failure(failure, company_id=company_id) for failure in failures]

    def pending_dual_control(self) -> List[Dict[str, Any]]:
        return self.manager.list_releases(status="DUAL_CONTROL")

    def tick(self, failures: List[Dict[str, Any]], company_id: Optional[str] = None) -> Dict[str, Any]:
        try:
            proposals = self.process_failures(failures, company_id=company_id)
        except EvolutionSuspendedError as exc:
            return {"status": "SUSPENDED", "reason": str(exc), "proposals": []}
        return {
            "status": "OK",
            "proposed": sum(1 for p in proposals if p.get("loop_status") == "PROPOSED"),
            "refused": sum(1 for p in proposals if p.get("loop_status") == "REFUSED"),
            "proposals": proposals,
        }


__all__ = ["SelfImprovementLoop"]
