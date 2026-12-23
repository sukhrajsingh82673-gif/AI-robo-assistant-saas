"""O4 — 12 Enterprise Corporate Workflows (persisted, SLA-tracked, reserved-decision gated).

Persists runs in ``corporate_workflow_runs`` (tenant + company isolated, PG16
forced RLS). Legal/employment/spending/filing decisions halt at
``AWAITING_OWNER_APPROVAL`` (never auto-executed by AI). Internal Audit strictly
enforces auditor independence (``auditor_employee_id != audited_owner_employee_id``).
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db
from core.evidence_service import evidence_service
from core.org_builder.schema import ensure_org_builder_schema

CORPORATE_WORKFLOW_SPECS: List[Dict[str, Any]] = [
    {
        "workflow_code": "order_to_cash",
        "title": "Order to Cash",
        "category": "REVENUE",
        "sla_hours": 48.0,
        "approvals_required": ["credit_limit_override"],
        "steps": [
            {"step": 1, "name": "Capture verified order / booking", "actor": "OPS", "reserved": False},
            {"step": 2, "name": "Deliver service or fulfill goods", "actor": "OPS", "reserved": False},
            {"step": 3, "name": "Issue tax invoice & verify ledger entry", "actor": "FIN", "reserved": False},
            {"step": 4, "name": "Reconcile payment receipt", "actor": "FIN", "reserved": False},
        ],
    },
    {
        "workflow_code": "procure_to_pay",
        "title": "Procure to Pay",
        "category": "FINANCE",
        "sla_hours": 72.0,
        "approvals_required": ["spend_above_limit"],
        "steps": [
            {"step": 1, "name": "Purchase requisition & budget check", "actor": "OPS", "reserved": False},
            {"step": 2, "name": "Approved vendor quote comparison", "actor": "FIN", "reserved": False},
            {"step": 3, "name": "Owner approval if above spending limit", "actor": "OWNER", "reserved": True},
            {"step": 4, "name": "3-way match (PO, GRN, Invoice) & schedule payment", "actor": "FIN", "reserved": False},
        ],
    },
    {
        "workflow_code": "hire_to_retire",
        "title": "Hire to Retire (Legal Actions Reserved)",
        "category": "PEOPLE",
        "sla_hours": 168.0,
        "approvals_required": ["hire_real_person", "fire_real_person", "sign_employment_contract"],
        "steps": [
            {"step": 1, "name": "Role requisition & job file check", "actor": "HR", "reserved": False},
            {"step": 2, "name": "Owner approval for hiring/employment contract", "actor": "OWNER", "reserved": True},
            {"step": 3, "name": "Onboarding checklist & SOP training assignment", "actor": "HR", "reserved": False},
            {"step": 4, "name": "Monthly KPI review & offboarding checklist", "actor": "HR", "reserved": False},
        ],
    },
    {
        "workflow_code": "incident_complaint_handling",
        "title": "Incident & Complaint Handling",
        "category": "OPERATIONS",
        "sla_hours": 24.0,
        "approvals_required": ["external_regulatory_notice"],
        "steps": [
            {"step": 1, "name": "Intake ticket & severity triage", "actor": "OPS", "reserved": False},
            {"step": 2, "name": "Containment & root-cause evidence capture", "actor": "OPS", "reserved": False},
            {"step": 3, "name": "Corrective action & Kaizen defect log", "actor": "QA", "reserved": False},
            {"step": 4, "name": "Closure verification & customer update", "actor": "OPS", "reserved": False},
        ],
    },
    {
        "workflow_code": "change_management",
        "title": "Change Management",
        "category": "GOVERNANCE",
        "sla_hours": 48.0,
        "approvals_required": ["high_risk_change_approval"],
        "steps": [
            {"step": 1, "name": "Change proposal & impact assessment", "actor": "TECH", "reserved": False},
            {"step": 2, "name": "Peer review & rollback plan verification", "actor": "QA", "reserved": False},
            {"step": 3, "name": "Approval gate (Owner if high-risk)", "actor": "OWNER", "reserved": True},
            {"step": 4, "name": "Rollout, post-check & SOP version bump", "actor": "TECH", "reserved": False},
        ],
    },
    {
        "workflow_code": "month_end_close",
        "title": "Month-End Financial Close",
        "category": "FINANCE",
        "sla_hours": 120.0,
        "approvals_required": ["statutory_close_signoff"],
        "steps": [
            {"step": 1, "name": "Sub-ledger & bank reconciliation", "actor": "FIN", "reserved": False},
            {"step": 2, "name": "Accruals, depreciation & tax draft pack", "actor": "FIN", "reserved": False},
            {"step": 3, "name": "Owner / Controller sign-off (prepare-only)", "actor": "OWNER", "reserved": True},
            {"step": 4, "name": "File locked close pack to Records/Finance", "actor": "FIN", "reserved": False},
        ],
    },
    {
        "workflow_code": "budget_approval",
        "title": "Budget Approval",
        "category": "FINANCE",
        "sla_hours": 96.0,
        "approvals_required": ["annual_or_dept_budget_owner_approval"],
        "steps": [
            {"step": 1, "name": "Draft department budget & ROI assumptions", "actor": "FIN", "reserved": False},
            {"step": 2, "name": "Cross-check against company spending cap", "actor": "CEO", "reserved": False},
            {"step": 3, "name": "Owner budget approval", "actor": "OWNER", "reserved": True},
            {"step": 4, "name": "Activate caps in Settings Control Centre", "actor": "FIN", "reserved": False},
        ],
    },
    {
        "workflow_code": "vendor_onboarding",
        "title": "Vendor Onboarding",
        "category": "PROCUREMENT",
        "sla_hours": 72.0,
        "approvals_required": ["sign_vendor_contract"],
        "steps": [
            {"step": 1, "name": "Collect vendor tax/bank docs & sanctions check", "actor": "FIN", "reserved": False},
            {"step": 2, "name": "Verify licence/compliance & conflict check", "actor": "COMP", "reserved": False},
            {"step": 3, "name": "Owner signature on master vendor agreement", "actor": "OWNER", "reserved": True},
            {"step": 4, "name": "Register vendor in Records & approved list", "actor": "FIN", "reserved": False},
        ],
    },
    {
        "workflow_code": "customer_onboarding",
        "title": "Customer Onboarding",
        "category": "REVENUE",
        "sla_hours": 48.0,
        "approvals_required": ["custom_legal_terms"],
        "steps": [
            {"step": 1, "name": "Verify customer brief, KYC & scope", "actor": "SALES", "reserved": False},
            {"step": 2, "name": "Provision workspace & welcome pack", "actor": "OPS", "reserved": False},
            {"step": 3, "name": "Confirm SLA kickoff & handoff evidence", "actor": "CS", "reserved": False},
        ],
    },
    {
        "workflow_code": "risk_register_review",
        "title": "Risk Register Review",
        "category": "RISK",
        "sla_hours": 72.0,
        "approvals_required": ["risk_acceptance"],
        "steps": [
            {"step": 1, "name": "Collect operational, legal & KPI breach signals", "actor": "RISK", "reserved": False},
            {"step": 2, "name": "Re-score likelihood, impact & mitigations", "actor": "RISK", "reserved": False},
            {"step": 3, "name": "Owner acceptance of residual high risks", "actor": "OWNER", "reserved": True},
        ],
    },
    {
        "workflow_code": "internal_audit",
        "title": "Internal Audit (Independent Auditor Required)",
        "category": "AUDIT",
        "sla_hours": 120.0,
        "approvals_required": ["audit_charter_approval"],
        "requires_independent_auditor": True,
        "steps": [
            {"step": 1, "name": "Assign independent auditor (must differ from audited owner)", "actor": "AUDIT", "reserved": False},
            {"step": 2, "name": "Sample SOP runs, ledger entries & Evidence Ledger hashes", "actor": "AUDIT", "reserved": False},
            {"step": 3, "name": "Publish findings & remediation deadlines to Owner", "actor": "AUDIT", "reserved": False},
        ],
    },
    {
        "workflow_code": "board_owner_reporting",
        "title": "Board & Owner Reporting",
        "category": "GOVERNANCE",
        "sla_hours": 48.0,
        "approvals_required": [],
        "steps": [
            {"step": 1, "name": "Gather verified KPI measurements & financials", "actor": "CEO", "reserved": False},
            {"step": 2, "name": "Verify zero fabricated numbers (no data yet where empty)", "actor": "FIN", "reserved": False},
            {"step": 3, "name": "Compile owner review pack & file to Strategy and board", "actor": "CEO", "reserved": False},
        ],
    },
]

SPEC_BY_CODE = {w["workflow_code"]: w for w in CORPORATE_WORKFLOW_SPECS}


class WorkflowGovernanceError(ValueError):
    """Raised on independence or state-machine violations."""


def seed_corporate_workflows(
    tenant_id: str,
    company_id: str,
    default_owner_employee_id: str = "",
) -> List[Dict[str, Any]]:
    """Idempotently ensure all 12 corporate workflows exist for a company."""
    ensure_org_builder_schema()
    now = time.time()
    seeded: List[Dict[str, Any]] = []
    with db.get_connection() as conn:
        for spec in CORPORATE_WORKFLOW_SPECS:
            existing = conn.execute(
                "SELECT * FROM corporate_workflow_runs WHERE tenant_id = ? AND company_id = ? "
                "AND workflow_code = ? ORDER BY created_at ASC LIMIT 1",
                (tenant_id, company_id, spec["workflow_code"]),
            ).fetchone()
            if existing:
                seeded.append(_row_to_dict(dict(existing)))
                continue
            run_id = f"cwf_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO corporate_workflow_runs (
                    run_id, tenant_id, company_id, workflow_code, title, category,
                    owner_employee_id, owner_position_id, auditor_employee_id,
                    audited_owner_employee_id, current_step_index, steps_json,
                    approvals_required_json, sla_hours, status, evidence_json,
                    last_event_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', '', 0, ?, ?, ?, 'READY', '[]', ?, ?, ?)
                """,
                (
                    run_id,
                    tenant_id,
                    company_id,
                    spec["workflow_code"],
                    spec["title"],
                    spec["category"],
                    default_owner_employee_id or "",
                    "",
                    json.dumps(spec["steps"]),
                    json.dumps(spec["approvals_required"]),
                    float(spec["sla_hours"]),
                    now,
                    now,
                    now,
                ),
            )
            seeded.append({
                "run_id": run_id,
                "workflow_code": spec["workflow_code"],
                "title": spec["title"],
                "category": spec["category"],
                "sla_hours": spec["sla_hours"],
                "status": "READY",
                "current_step_index": 0,
                "steps": spec["steps"],
                "approvals_required": spec["approvals_required"],
                "evidence": [],
            })
        conn.commit()
    return seeded


def list_workflow_runs(tenant_id: str, company_id: str) -> List[Dict[str, Any]]:
    ensure_org_builder_schema()
    with db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM corporate_workflow_runs WHERE tenant_id = ? AND company_id = ? ORDER BY created_at ASC",
            (tenant_id, company_id),
        ).fetchall()
    return [_row_to_dict(dict(r)) for r in rows]


def start_corporate_workflow(
    tenant_id: str,
    company_id: str,
    workflow_code: str,
    *,
    owner_employee_id: str = "",
    auditor_employee_id: str = "",
    audited_owner_employee_id: str = "",
    actor_id: str = "system",
) -> Dict[str, Any]:
    ensure_org_builder_schema()
    spec = SPEC_BY_CODE.get(str(workflow_code or "").strip().lower())
    if not spec:
        raise WorkflowGovernanceError(f"Unknown corporate workflow '{workflow_code}'.")

    if spec.get("requires_independent_auditor"):
        if not auditor_employee_id or not audited_owner_employee_id:
            raise WorkflowGovernanceError(
                "INTERNAL_AUDIT_REQUIRES_INDEPENDENT_AUDITOR: Both auditor_employee_id and audited_owner_employee_id are required."
            )
        if auditor_employee_id == audited_owner_employee_id:
            raise WorkflowGovernanceError(
                "INDEPENDENCE_VIOLATION: Internal audit must be performed by an agent/person independent of the audited owner."
            )

    now = time.time()
    run_id = f"cwf_{uuid.uuid4().hex[:12]}"
    steps = list(spec["steps"])
    first_reserved = bool(steps and steps[0].get("reserved"))
    status = "AWAITING_OWNER_APPROVAL" if first_reserved else "IN_PROGRESS"
    ev_entry = {"step": 0, "event": "STARTED", "actor": actor_id, "at": now}
    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO corporate_workflow_runs (
                run_id, tenant_id, company_id, workflow_code, title, category,
                owner_employee_id, owner_position_id, auditor_employee_id,
                audited_owner_employee_id, current_step_index, steps_json,
                approvals_required_json, sla_hours, status, evidence_json,
                last_event_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                tenant_id,
                company_id,
                spec["workflow_code"],
                spec["title"],
                spec["category"],
                owner_employee_id,
                auditor_employee_id,
                audited_owner_employee_id,
                json.dumps(steps),
                json.dumps(spec["approvals_required"]),
                float(spec["sla_hours"]),
                status,
                json.dumps([ev_entry]),
                now,
                now,
                now,
            ),
        )
        conn.commit()
    try:
        evidence_service.log_action(
            tenant_id=tenant_id,
            action_type=f"CORPORATE_WORKFLOW_START:{spec['workflow_code']}",
            actor=actor_id,
            details={"run_id": run_id, "company_id": company_id, "status": status},
        )
    except Exception:
        pass
    return {
        "run_id": run_id,
        "workflow_code": spec["workflow_code"],
        "title": spec["title"],
        "status": status,
        "current_step_index": 0,
        "steps": steps,
        "approvals_required": spec["approvals_required"],
        "auditor_employee_id": auditor_employee_id,
        "audited_owner_employee_id": audited_owner_employee_id,
        "evidence": [ev_entry],
    }


def advance_corporate_workflow(
    tenant_id: str,
    company_id: str,
    run_id: str,
    *,
    actor_id: str = "system",
    actor_role: str = "",
    approval_id: str = "",
    note: str = "",
) -> Dict[str, Any]:
    """Advance workflow step. Completely ignores any caller-supplied owner_approved flag.

    A reserved-decision step advances ONLY when the caller is the authenticated OWNER
    role AND references an APPROVED record in ``approvals`` for this tenant+company.
    """
    ensure_org_builder_schema()
    now = time.time()
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM corporate_workflow_runs WHERE run_id = ? AND tenant_id = ? AND company_id = ?",
            (run_id, tenant_id, company_id),
        ).fetchone()
        if not row:
            raise WorkflowGovernanceError("Workflow run not found in this company.")
        data = dict(row)
        steps = json.loads(data.get("steps_json") or "[]")
        evidence = json.loads(data.get("evidence_json") or "[]")
        idx = int(data.get("current_step_index") or 0)
        if data["status"] == "COMPLETED":
            return _row_to_dict(data)
        verified_approval_id = ""
        if idx < len(steps) and steps[idx].get("reserved"):
            if str(actor_role or "").upper() != "OWNER":
                raise WorkflowGovernanceError(
                    f"OWNER_APPROVAL_REQUIRED: Step '{steps[idx]['name']}' requires the authenticated OWNER role."
                )
            if not approval_id:
                raise WorkflowGovernanceError(
                    f"RESERVED_HUMAN_DECISION: Step '{steps[idx]['name']}' requires an APPROVED approval_id recorded in the Approvals system."
                )
            apr = conn.execute(
                "SELECT request_id, status FROM approvals WHERE request_id = ? AND tenant_id = ? AND company_id = ?",
                (approval_id, tenant_id, company_id),
            ).fetchone()
            if not apr or str(apr[1] or "").upper() != "APPROVED":
                raise WorkflowGovernanceError(
                    f"RESERVED_HUMAN_DECISION: Approval '{approval_id}' is missing or not APPROVED."
                )
            verified_approval_id = str(apr[0])
        evidence.append({
            "step": idx,
            "name": steps[idx]["name"] if idx < len(steps) else "",
            "actor": actor_id,
            "actor_role": actor_role,
            "approval_id": verified_approval_id,
            "note": note,
            "at": now,
        })
        next_idx = idx + 1
        if next_idx >= len(steps):
            new_status = "COMPLETED"
        elif steps[next_idx].get("reserved"):
            new_status = "AWAITING_OWNER_APPROVAL"
        else:
            new_status = "IN_PROGRESS"
        conn.execute(
            "UPDATE corporate_workflow_runs SET current_step_index = ?, status = ?, "
            "evidence_json = ?, last_event_at = ?, updated_at = ? "
            "WHERE run_id = ? AND tenant_id = ? AND company_id = ?",
            (next_idx, new_status, json.dumps(evidence), now, now, run_id, tenant_id, company_id),
        )
        conn.commit()
    return {
        "run_id": run_id,
        "workflow_code": data["workflow_code"],
        "status": new_status,
        "current_step_index": next_idx,
        "steps": steps,
        "evidence": evidence,
    }


def _row_to_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "workflow_code": row["workflow_code"],
        "title": row["title"],
        "category": row.get("category") or "CORPORATE",
        "owner_employee_id": row.get("owner_employee_id") or "",
        "auditor_employee_id": row.get("auditor_employee_id") or "",
        "audited_owner_employee_id": row.get("audited_owner_employee_id") or "",
        "current_step_index": int(row.get("current_step_index") or 0),
        "steps": json.loads(row.get("steps_json") or "[]"),
        "approvals_required": json.loads(row.get("approvals_required_json") or "[]"),
        "sla_hours": float(row.get("sla_hours") or 72.0),
        "status": row["status"],
        "evidence": json.loads(row.get("evidence_json") or "[]"),
        "updated_at": row.get("updated_at"),
    }
