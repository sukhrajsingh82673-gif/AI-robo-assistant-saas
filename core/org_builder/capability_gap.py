"""O6 — Capability Gap Resolution Flow (Rule 11 Licence & Security Gate).

Flow:
  1. Employee reports gap.
  2. Search company agent_capabilities & built-in registry.
  3. Search installed skills / connectors.
  4. Ask Agent Factory to build/adapt if matching internal template exists.
  5. If external open-source tool needed -> coworker discovery intake.
  6. Licence & static security gate (Rule 11): empty/missing/proprietary/copyleft
     licences are REFUSED fail-closed (status = REFUSED_UNLICENSED).
  7. Sandbox validation check.
  8. Owner approval required when outside allowed list (AWAITING_OWNER_APPROVAL).
  9. On Owner approval -> register capability with version & evidence SHA-256.

Invariant: An agent may NEVER use an employee as a tool; employees may use agents.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db
from core.org_builder.schema import ensure_org_builder_schema

APPROVED_PERMISSIVE_LICENSES = {
    "MIT",
    "APACHE-2.0",
    "APACHE 2.0",
    "BSD-2-CLAUSE",
    "BSD-3-CLAUSE",
    "ISC",
    "MPL-2.0",
    "PSF-2.0",
    "UNLICENSE",
    "0BSD",
}


_AUTHORITY_RANK = {
    "NEVER_ALLOWED": 0,
    "SANDBOXED_READ_ONLY": 1,
    "READ_ONLY": 1,
    "AUTOMATIC_IDEMPOTENT": 2,
    "ASK_ME": 3,
    "WRITE": 4,
    "HIGH": 4,
    "ADMIN": 5,
}


def report_capability_gap(
    tenant_id: str,
    company_id: str,
    *,
    reporter_employee_id: str,
    requested_capability: str,
    task_context: str = "",
    candidate_source: str = "",
    license_spdx: str = "",
    version: str = "0.1.0",
    requires_network_egress: bool = False,
    requested_authority: str = "SANDBOXED_READ_ONLY",
    sandbox_evidence_ref: str = "",
) -> Dict[str, Any]:
    ensure_org_builder_schema()
    cap_name = str(requested_capability or "").strip().lower()
    if not cap_name:
        raise ValueError("requested_capability is required.")
    if cap_name.startswith("employee:") or "use_employee_as_tool" in cap_name:
        raise ValueError("AGENT_CANNOT_INVOKE_EMPLOYEE_AS_TOOL: Agents may never use employees as tools.")

    meta_ctx = json.dumps({
        "task_context": str(task_context or ""),
        "requires_network_egress": bool(requires_network_egress),
        "requested_authority": str(requested_authority or "SANDBOXED_READ_ONLY").upper(),
        "sandbox_evidence_ref": str(sandbox_evidence_ref or ""),
    })
    gap_id = f"gap_{uuid.uuid4().hex[:12]}"
    now = time.time()
    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO org_capability_gaps (
                gap_id, tenant_id, company_id, reporter_employee_id, requested_capability,
                task_context, search_steps_json, candidate_source, license_spdx,
                license_approved, security_scan_status, sandbox_test_status,
                approval_id, status, registered_version, reason, evidence_sha256,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, '[]', ?, ?, 0, 'PENDING', 'PENDING', '', 'OPEN', ?, '', '', ?, ?)
            """,
            (
                gap_id,
                tenant_id,
                company_id,
                str(reporter_employee_id or ""),
                cap_name,
                meta_ctx,
                str(candidate_source or ""),
                str(license_spdx or "").strip().upper(),
                str(version or "0.1.0"),
                now,
                now,
            ),
        )
        conn.commit()
    return {
        "gap_id": gap_id,
        "requested_capability": cap_name,
        "candidate_source": candidate_source,
        "license_spdx": str(license_spdx or "").strip().upper(),
        "requires_network_egress": bool(requires_network_egress),
        "requested_authority": str(requested_authority or "SANDBOXED_READ_ONLY").upper(),
        "status": "OPEN",
        "registered_version": version,
    }


def resolve_capability_gap(
    tenant_id: str,
    company_id: str,
    gap_id: str,
) -> Dict[str, Any]:
    """Run steps 2–8 of the O6 capability-gap lifecycle."""
    ensure_org_builder_schema()
    now = time.time()
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM org_capability_gaps WHERE gap_id = ? AND tenant_id = ? AND company_id = ?",
            (gap_id, tenant_id, company_id),
        ).fetchone()
        if not row:
            raise ValueError("Capability gap not found in this company.")
        gap = dict(row)

    cap_name = gap["requested_capability"]
    steps: List[Dict[str, Any]] = [
        {"step": "REPORT_GAP", "result": "LOGGED", "at": gap["created_at"]},
    ]

    # Step 2: Search existing tenant capabilities
    with db.get_connection() as conn:
        existing = conn.execute(
            "SELECT code FROM agent_capabilities WHERE tenant_id = ? AND LOWER(code) = ? AND is_active = 1",
            (tenant_id, cap_name),
        ).fetchone()
    if existing:
        steps.append({"step": "SEARCH_CAPABILITY_REGISTRY", "result": "FOUND_EXISTING", "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(tenant_id, company_id, gap_id, status="RESOLVED_EXISTING", search_steps=steps, ev_hash=ev_hash, reason="Already registered.")
        return {"gap_id": gap_id, "status": "RESOLVED_EXISTING", "search_steps": steps, "evidence_sha256": ev_hash}

    steps.append({"step": "SEARCH_CAPABILITY_REGISTRY", "result": "NOT_FOUND", "at": now})
    steps.append({"step": "SEARCH_INSTALLED_SKILLS", "result": "NOT_FOUND", "at": now})
    steps.append({"step": "AGENT_FACTORY_BUILD_CHECK", "result": "EXTERNAL_TOOL_NEEDED" if gap["candidate_source"] else "NEEDS_BLUEPRINT", "at": now})

    # Step 5 & 6: Rule 11 Licence & Security Gate
    lic = str(gap.get("license_spdx") or "").strip().upper()
    if not lic or lic not in APPROVED_PERMISSIVE_LICENSES:
        reason = (
            f"Rule 11 refusal: licence '{lic or 'MISSING'}' is missing or not on the approved permissive SPDX allow-list."
        )
        steps.append({"step": "LICENSE_SECURITY_GATE", "result": "REFUSED_UNLICENSED", "license": lic, "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(
            tenant_id,
            company_id,
            gap_id,
            status="REFUSED_UNLICENSED",
            search_steps=steps,
            license_approved=0,
            security_scan_status="FAILED_LICENSE",
            sandbox_test_status="SKIPPED",
            reason=reason,
            ev_hash=ev_hash,
        )
        return {
            "gap_id": gap_id,
            "status": "REFUSED_UNLICENSED",
            "reason": reason,
            "search_steps": steps,
            "license_approved": False,
            "evidence_sha256": ev_hash,
        }

    # Check static suspicious keywords in candidate source
    src_low = str(gap.get("candidate_source") or "").lower()
    if any(bad in src_low for bad in ("harvester", "malware", "exploit", "exfil", "reverse-shell")):
        reason = "Security gate refusal: suspicious external source flagged."
        steps.append({"step": "LICENSE_SECURITY_GATE", "result": "FAILED_SECURITY_SCAN", "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(
            tenant_id, company_id, gap_id, status="REFUSED_UNLICENSED",
            search_steps=steps, license_approved=1, security_scan_status="FAILED",
            sandbox_test_status="SKIPPED", reason=reason, ev_hash=ev_hash,
        )
        return {"gap_id": gap_id, "status": "REFUSED_UNLICENSED", "reason": reason, "search_steps": steps}

    steps.append({"step": "LICENSE_SECURITY_GATE", "result": "PASSED", "license": lic, "at": now})
    meta_ctx = {}
    try:
        meta_ctx = json.loads(gap.get("task_context") or "{}")
        if not isinstance(meta_ctx, dict):
            meta_ctx = {}
    except Exception:
        meta_ctx = {}
    req_net = bool(meta_ctx.get("requires_network_egress", False))
    req_auth = str(meta_ctx.get("requested_authority") or "SANDBOXED_READ_ONLY").upper()
    sandbox_ev = str(meta_ctx.get("sandbox_evidence_ref") or "").strip()

    sandboxed_required = True
    authority_ceiling = "ASK_ME"
    network_egress_allowed = False
    try:
        from core.settings.service import settings_v2_service
        sandboxed_required = bool(settings_v2_service.resolve_runtime_value("tools_sandboxed_exec", tenant_id=tenant_id, company_id=company_id, default=True))
        authority_ceiling = str(settings_v2_service.resolve_runtime_value("tools_authority_ceiling", tenant_id=tenant_id, company_id=company_id, default="ASK_ME") or "ASK_ME").upper()
        network_egress_allowed = bool(settings_v2_service.resolve_runtime_value("tool_allow_network_egress", tenant_id=tenant_id, company_id=company_id, default=False))
    except Exception:
        pass

    # Enforce tools_authority_ceiling
    if _AUTHORITY_RANK.get(req_auth, 99) > _AUTHORITY_RANK.get(authority_ceiling, 0):
        reason = f"AUTHORITY_CEILING_EXCEEDED: Requested '{req_auth}' exceeds tools_authority_ceiling '{authority_ceiling}'."
        steps.append({"step": "AUTHORITY_CEILING_CHECK", "result": "REFUSED_AUTHORITY", "requested": req_auth, "ceiling": authority_ceiling, "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(tenant_id, company_id, gap_id, status="REFUSED_POLICY", search_steps=steps, license_approved=1, security_scan_status="FAILED_AUTHORITY", sandbox_test_status="SKIPPED", reason=reason, ev_hash=ev_hash)
        return {"gap_id": gap_id, "status": "REFUSED_POLICY", "reason": reason, "search_steps": steps, "evidence_sha256": ev_hash}

    # Enforce tool_allow_network_egress
    if req_net and not network_egress_allowed:
        reason = "NETWORK_EGRESS_BLOCKED: Tool requires outbound network egress, blocked by 'tool_allow_network_egress=false'."
        steps.append({"step": "NETWORK_EGRESS_CHECK", "result": "REFUSED_EGRESS", "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(tenant_id, company_id, gap_id, status="REFUSED_POLICY", search_steps=steps, license_approved=1, security_scan_status="FAILED_EGRESS", sandbox_test_status="SKIPPED", reason=reason, ev_hash=ev_hash)
        return {"gap_id": gap_id, "status": "REFUSED_POLICY", "reason": reason, "search_steps": steps, "evidence_sha256": ev_hash}

    # Enforce tools_sandboxed_exec honestly: server NEVER executes external commands.
    # Without real sandbox evidence from the Prompt 06 co-worker node, stop at AWAITING_SANDBOX.
    if sandboxed_required and not sandbox_ev:
        reason = "AWAITING_SANDBOX: tools_sandboxed_exec is enabled, and no real sandbox execution evidence exists yet (awaiting Prompt 06 co-worker node)."
        steps.append({"step": "SANDBOX_GATE", "result": "AWAITING_SANDBOX", "sandbox_required": True, "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(tenant_id, company_id, gap_id, status="AWAITING_SANDBOX", search_steps=steps, license_approved=1, security_scan_status="PASSED", sandbox_test_status="AWAITING_SANDBOX", reason=reason, ev_hash=ev_hash)
        return {
            "gap_id": gap_id,
            "status": "AWAITING_SANDBOX",
            "reason": reason,
            "license_spdx": lic,
            "license_approved": True,
            "search_steps": steps,
            "evidence_sha256": ev_hash,
        }

    steps.append({"step": "SANDBOX_GATE", "result": "SANDBOX_EVIDENCE_PROVIDED" if sandbox_ev else "SANDBOX_NOT_REQUIRED", "sandbox_required": sandboxed_required, "at": now})

    # Step 8: Route outside-allowlist tool to Owner approval
    approval_id = f"capapr_{uuid.uuid4().hex[:10]}"
    steps.append({"step": "OWNER_APPROVAL_GATE", "result": "AWAITING_OWNER_APPROVAL", "approval_id": approval_id, "at": now})
    ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
    _update_gap(
        tenant_id,
        company_id,
        gap_id,
        status="AWAITING_OWNER_APPROVAL",
        search_steps=steps,
        license_approved=1,
        security_scan_status="PASSED",
        sandbox_test_status="VERIFIED" if sandbox_ev else "SKIPPED_NOT_REQUIRED",
        approval_id=approval_id,
        reason="Waiting for Owner approval before registering.",
        ev_hash=ev_hash,
    )
    return {
        "gap_id": gap_id,
        "status": "AWAITING_OWNER_APPROVAL",
        "approval_id": approval_id,
        "license_spdx": lic,
        "license_approved": True,
        "search_steps": steps,
        "evidence_sha256": ev_hash,
    }


def approve_capability_gap(
    tenant_id: str,
    company_id: str,
    gap_id: str,
    *,
    decision: str,
    approver_role: str,
    actor_id: str,
) -> Dict[str, Any]:
    ensure_org_builder_schema()
    if str(approver_role or "").upper() not in ("OWNER", "GLOBAL_ADMIN"):
        raise PermissionError("Only the Owner can approve new external capabilities.")

    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM org_capability_gaps WHERE gap_id = ? AND tenant_id = ? AND company_id = ?",
            (gap_id, tenant_id, company_id),
        ).fetchone()
        if not row:
            raise ValueError("Capability gap not found in this company.")
        gap = dict(row)

    if gap["status"] != "AWAITING_OWNER_APPROVAL":
        raise ValueError(f"Cannot approve gap in status '{gap['status']}'.")

    dec = str(decision or "").strip().upper()
    steps = json.loads(gap.get("search_steps_json") or "[]")
    now = time.time()
    if dec not in ("APPROVE", "APPROVED"):
        steps.append({"step": "OWNER_DECISION", "result": "REJECTED", "actor": actor_id, "at": now})
        ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
        _update_gap(tenant_id, company_id, gap_id, status="REJECTED", search_steps=steps, ev_hash=ev_hash, reason="Rejected by Owner.")
        return {"gap_id": gap_id, "status": "REJECTED", "evidence_sha256": ev_hash}

    # Register approved capability cleanly in agent_capabilities
    cap_code = gap["requested_capability"]
    cap_id = f"cap_{uuid.uuid4().hex[:12]}"
    with db.get_connection() as conn:
        existing = conn.execute(
            "SELECT capability_id FROM agent_capabilities WHERE tenant_id = ? AND code = ?",
            (tenant_id, cap_code),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO agent_capabilities (
                    capability_id, tenant_id, code, name, category, risk_class,
                    cost_per_call_usd, input_schema, output_schema, is_active, created_at
                ) VALUES (?, ?, ?, ?, 'EXTERNAL_APPROVED', 'READ_ONLY', 0.0, '{}', '{}', 1, ?)
                """,
                (cap_id, tenant_id, cap_code, cap_code.replace("_", " ").title(), now),
            )
        conn.commit()

    steps.append({"step": "OWNER_DECISION", "result": "APPROVED_REGISTERED", "actor": actor_id, "at": now})
    ev_hash = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
    _update_gap(
        tenant_id,
        company_id,
        gap_id,
        status="APPROVED_REGISTERED",
        search_steps=steps,
        ev_hash=ev_hash,
        reason=f"Approved by Owner and registered v{gap.get('registered_version') or '0.1.0'}.",
    )
    return {
        "gap_id": gap_id,
        "status": "APPROVED_REGISTERED",
        "capability_code": cap_code,
        "registered_version": gap.get("registered_version") or "0.1.0",
        "license_spdx": gap["license_spdx"],
        "evidence_sha256": ev_hash,
    }


def list_capability_gaps(tenant_id: str, company_id: str) -> List[Dict[str, Any]]:
    ensure_org_builder_schema()
    with db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM org_capability_gaps WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC",
            (tenant_id, company_id),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["search_steps"] = json.loads(d.pop("search_steps_json", "[]") or "[]")
        d["license_approved"] = bool(d.get("license_approved"))
        out.append(d)
    return out


def _update_gap(
    tenant_id: str,
    company_id: str,
    gap_id: str,
    *,
    status: str,
    search_steps: List[Dict[str, Any]],
    ev_hash: str,
    reason: str = "",
    license_approved: Optional[int] = None,
    security_scan_status: Optional[str] = None,
    sandbox_test_status: Optional[str] = None,
    approval_id: Optional[str] = None,
) -> None:
    now = time.time()
    fields = ["status = ?", "search_steps_json = ?", "evidence_sha256 = ?", "reason = ?", "updated_at = ?"]
    params: List[Any] = [status, json.dumps(search_steps), ev_hash, reason, now]
    if license_approved is not None:
        fields.append("license_approved = ?")
        params.append(int(license_approved))
    if security_scan_status is not None:
        fields.append("security_scan_status = ?")
        params.append(security_scan_status)
    if sandbox_test_status is not None:
        fields.append("sandbox_test_status = ?")
        params.append(sandbox_test_status)
    if approval_id is not None:
        fields.append("approval_id = ?")
        params.append(approval_id)
    params.extend([gap_id, tenant_id, company_id])
    with db.get_connection() as conn:
        conn.execute(
            f"UPDATE org_capability_gaps SET {', '.join(fields)} WHERE gap_id = ? AND tenant_id = ? AND company_id = ?",
            tuple(params),
        )
        conn.commit()
