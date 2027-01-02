"""
ZONATA Universal AI Co-worker Fabric — Evidence Ledger Adapter
Formats execution results, provider traces, authorization tokens, and verification
proofs into cryptographic evidence packages appended to the sovereign EvidenceLedger.
"""

from typing import Dict, List, Optional, Any
import time
import os
import hashlib
import json
from .contracts import ExecutionResult, VerificationResult, TaskNode
from ..evidence_ledger import EvidenceLedger
from ..models import EvidencePackage, PhysicalVerification, EvidenceStatus

class EvidenceLedgerAdapter:
    """
    Binds the Co-worker Fabric to the sovereign EvidenceLedger.
    Guarantees tamper-evident auditability for every consequential action.
    """

    def __init__(self, tenant_id: str = "tnt_primary", ledger: Optional[EvidenceLedger] = None):
        self.tenant_id = tenant_id
        if ledger is None:
            from ..tenancy import tenant_ledger_path
            self.ledger = EvidenceLedger(tenant_ledger_path(tenant_id))
        else:
            self.ledger = ledger

    def record_coworker_action(
        self,
        mission_id: str,
        task: TaskNode,
        result: ExecutionResult,
        verification: VerificationResult,
        authorization_id: str
    ) -> str:
        """
        Creates an EvidencePackage and records it to the Merkle Evidence Ledger.
        Returns the cryptographic digest of the recorded block.
        """
        # Construct physical verification entries
        phys_verifs: List[PhysicalVerification] = [
            PhysicalVerification(
                check_type="provider_execution",
                target_path=task.capability_id,
                expected_val="SUCCESS",
                actual_val=result.status,
                verified=(result.status == "SUCCESS"),
                details=f"Provider: {result.provider_id}, duration: {result.duration_ms:.1f}ms"
            ),
            PhysicalVerification(
                check_type="independent_verification",
                target_path=verification.verified_by,
                expected_val="VERIFIED",
                actual_val=verification.status.value,
                verified=(verification.status.value in ["VERIFIED", "PARTIALLY_VERIFIED"]),
                details=f"Confidence: {verification.confidence:.2f}, Notes: {verification.discrepancy_notes or 'OK'}"
            )
        ]

        metadata = {
            "tenant_id": self.tenant_id,
            "mission_id": mission_id,
            "task_id": task.task_id,
            "capability_id": task.capability_id,
            "provider_id": result.provider_id,
            "authorization_id": authorization_id,
            "idempotency_key": task.idempotency_key,
            "evidence_items": result.evidence,
            "verification_details": verification.evidence_details
        }

        pkg = self.ledger.seal_evidence(
            action_id=task.task_id,
            mission_id=mission_id,
            agent_id=f"coworker_{task.selected_provider or 'unknown'}",
            verifications=phys_verifs,
            metadata=metadata,
        )
        return str(getattr(pkg, "sha256_digest", "") or getattr(pkg, "evidence_id", ""))
