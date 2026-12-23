"""Continuous Self-Adoption & Evolution Engine (Blocker 2 — Propose-Only & Owner Approval).

Security invariants:
  - ``POST /api/org/evolve`` is STRICTLY PROPOSE-ONLY: inserts an
    ``org_evolution_events`` row with ``status='PROPOSED'``,
    ``requires_owner_approval=1``, and a linked ``ApprovalPipeline`` request.
    It NEVER modifies ``company_org_blueprints``, NEVER deletes or replaces
    regulatory rows, and NEVER stores an unapproved tool.
  - ``added_tools`` must pass the Rule 11 permissive SPDX licence allow-list
    AND avoid forbidden/unlicensed sources, or the proposal is refused (422).
  - Rate-limited per tenant/company via Settings key ``org_evolve_rpm_limit``.
  - Applying a proposal is a separate OWNER-only step through ``ApprovalPipeline``.
  - Regulatory refreshes create a new ``version`` and mark prior rows ``is_active=0``
    (full audit history preserved).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from core.approvals import ApprovalPipeline
from core.db import db
from core.org_builder.archetypes import build_regulatory_checklist
from core.org_builder.capability_gap import APPROVED_PERMISSIVE_LICENSES
from core.org_builder.schema import ensure_org_builder_schema

_RATE_LOCK = threading.Lock()
_EVOLVE_WINDOWS: Dict[str, List[float]] = {}


class EvolutionRateLimitError(Exception):
    """Raised when org_evolve_rpm_limit is exceeded."""


class EvolutionPolicyError(ValueError):
    """Raised when proposed tools/changes violate Rule 11 or approval policy."""


def check_evolve_rate_limit(tenant_id: str, company_id: str) -> int:
    """Enforce ``org_evolve_rpm_limit`` per tenant/company (60s sliding window)."""
    limit = 10
    try:
        from core.settings.service import settings_v2_service
        val = settings_v2_service.resolve_runtime_value(
            "org_evolve_rpm_limit",
            tenant_id=tenant_id,
            company_id=company_id,
            default=10,
        )
        if val is not None:
            limit = max(1, int(val))
    except Exception:
        limit = 10

    now = time.time()
    key = f"{tenant_id}:{company_id}"
    with _RATE_LOCK:
        hits = [t for t in _EVOLVE_WINDOWS.get(key, []) if now - t < 60.0]
        if len(hits) >= limit:
            raise EvolutionRateLimitError(
                f"RATE_LIMITED: /api/org/evolve exceeded org_evolve_rpm_limit ({limit}/min)."
            )
        hits.append(now)
        _EVOLVE_WINDOWS[key] = hits
    return limit


def _validate_added_tools(added_tools: Optional[List[Dict[str, Any]]]) -> None:
    for tool in added_tools or []:
        if not isinstance(tool, dict):
            raise EvolutionPolicyError("LICENSE_REFUSED: Each added_tool entry must be an object.")
        lic = str(tool.get("license_spdx") or "").strip().upper()
        if not lic or lic not in APPROVED_PERMISSIVE_LICENSES:
            raise EvolutionPolicyError(
                f"LICENSE_REFUSED: Proposed tool '{tool.get('tool_id') or 'unknown'}' lacks an approved permissive SPDX licence (got '{lic or 'MISSING'}')."
            )
        tid = str(tool.get("tool_id") or "").lower()
        if any(bad in tid for bad in ("malware", "exploit", "harvester", "admin_override", "root")):
            raise EvolutionPolicyError(f"TOOL_POLICY_REFUSED: Tool '{tid}' is prohibited.")


def evolve_organisation(
    tenant_id: str,
    company_id: str,
    *,
    trigger: str = "scheduled_review",
    actor_id: str = "system",
    style_updates: Optional[Dict[str, Any]] = None,
    added_skills: Optional[List[str]] = None,
    added_tools: Optional[List[Dict[str, Any]]] = None,
    refresh_regulatory: bool = False,
    country: str = "",
) -> Dict[str, Any]:
    """Create a PROPOSE-only evolution event awaiting authenticated OWNER approval."""
    ensure_org_builder_schema()
    check_evolve_rate_limit(tenant_id, company_id)
    _validate_added_tools(added_tools)

    now = time.time()
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM company_org_blueprints WHERE tenant_id = ? AND company_id = ?",
            (tenant_id, company_id),
        ).fetchone()
        if not row:
            raise ValueError("Organisation blueprint not built yet for this company.")
        bp = dict(row)

    proposed_version = int(bp.get("version") or 1) + 1
    changes_summary: Dict[str, Any] = {
        "trigger": trigger,
        "style_updates": style_updates or {},
        "added_skills": list(added_skills or []),
        "added_tools": list(added_tools or []),
        "refresh_regulatory": bool(refresh_regulatory),
        "country": country,
    }

    ev_id = f"evo_{uuid.uuid4().hex[:12]}"
    ev_hash = hashlib.sha256(
        json.dumps({"proposed_version": proposed_version, "changes": changes_summary, "at": now}, sort_keys=True).encode()
    ).hexdigest()

    approval = ApprovalPipeline.create_request(
        tenant_id=tenant_id,
        company_id=company_id,
        agent_id=actor_id,
        action_desc=f"Apply organisation evolution proposal {ev_id} (v{proposed_version})",
        reason=f"Trigger: {trigger}. Changes require Owner approval before modifying blueprint or regulatory rows.",
        risk_level="HIGH",
        consequence="Updates org blueprint version, style/skills/approved tools, or creates versioned regulatory checklist.",
    )
    approval_id = str(approval.get("request_id") or "")

    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO org_evolution_events (
                event_id, tenant_id, company_id, blueprint_version, trigger_type,
                changes_json, actor_id, requires_owner_approval, approval_id, status,
                evidence_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'PROPOSED', ?, ?)
            """,
            (
                ev_id,
                tenant_id,
                company_id,
                proposed_version,
                trigger,
                json.dumps(changes_summary),
                actor_id,
                approval_id,
                ev_hash,
                now,
            ),
        )
        conn.commit()

    return {
        "success": True,
        "event_id": ev_id,
        "blueprint_id": bp["blueprint_id"],
        "version": int(bp.get("version") or 1),
        "proposed_version": proposed_version,
        "trigger": trigger,
        "status": "PROPOSED",
        "requires_owner_approval": True,
        "approval_id": approval_id,
        "evidence_sha256": ev_hash,
    }


def apply_evolution_proposal(
    tenant_id: str,
    company_id: str,
    event_id: str,
    *,
    approver_user: Dict[str, Any],
) -> Dict[str, Any]:
    """OWNER-only step: record ApprovalPipeline decision and apply a PROPOSED evolution."""
    ensure_org_builder_schema()
    role = str((approver_user or {}).get("role") or "").upper()
    if role != "OWNER":
        raise PermissionError("OWNER_APPROVAL_REQUIRED: Only the authenticated OWNER role can apply evolution proposals.")

    now = time.time()
    with db.get_connection() as conn:
        ev_row = conn.execute(
            "SELECT * FROM org_evolution_events WHERE event_id = ? AND tenant_id = ? AND company_id = ?",
            (event_id, tenant_id, company_id),
        ).fetchone()
        if not ev_row:
            raise ValueError("Evolution proposal not found in this company.")
        ev = dict(ev_row)
        if ev["status"] != "PROPOSED":
            raise ValueError(f"Evolution proposal is already in status '{ev['status']}'.")
        bp_row = conn.execute(
            "SELECT * FROM company_org_blueprints WHERE tenant_id = ? AND company_id = ?",
            (tenant_id, company_id),
        ).fetchone()
        if not bp_row:
            raise ValueError("Organisation blueprint not found.")
        bp = dict(bp_row)

    changes = json.loads(ev.get("changes_json") or "{}")
    _validate_added_tools(changes.get("added_tools"))

    if ev.get("approval_id"):
        ApprovalPipeline.decide_request(
            tenant_id=tenant_id,
            request_id=ev["approval_id"],
            approver_user=approver_user,
            approved=True,
            company_id=company_id,
        )

    new_version = int(bp.get("version") or 1) + 1
    style = json.loads(bp.get("style_profile_json") or "{}")
    if changes.get("style_updates"):
        style.update({k: v for k, v in changes["style_updates"].items() if k and v is not None})

    evo_state = json.loads(bp.get("evolution_state_json") or "{}")
    skills = list(evo_state.get("adopted_skills") or [])
    for sk in changes.get("added_skills") or []:
        s = str(sk or "").strip()
        if s and s not in skills:
            skills.append(s)
    evo_state["adopted_skills"] = skills
    evo_state["last_evolved_at"] = now
    evo_state["last_trigger"] = ev["trigger_type"]

    tool_matrix = json.loads(bp.get("tool_matrix_json") or "[]")
    if changes.get("added_tools"):
        tool_matrix.extend(changes["added_tools"])

    with db.get_connection() as conn:
        conn.execute(
            """
            UPDATE company_org_blueprints
            SET version = ?, style_profile_json = ?, evolution_state_json = ?,
                tool_matrix_json = ?, updated_at = ?
            WHERE blueprint_id = ? AND tenant_id = ? AND company_id = ?
            """,
            (new_version, json.dumps(style), json.dumps(evo_state), json.dumps(tool_matrix), now, bp["blueprint_id"], tenant_id, company_id),
        )
        if changes.get("refresh_regulatory"):
            eff_country = str(changes.get("country") or "").strip().upper()
            if not eff_country:
                comp = conn.execute(
                    "SELECT country FROM companies WHERE company_id = ? AND tenant_id = ?",
                    (company_id, tenant_id),
                ).fetchone()
                eff_country = (comp["country"] if comp else "IN") or "IN"
            # Preserve prior regulatory versions (mark inactive, never DELETE!)
            max_ver_row = conn.execute(
                "SELECT COALESCE(MAX(version), 1) FROM company_regulatory_items WHERE tenant_id = ? AND company_id = ?",
                (tenant_id, company_id),
            ).fetchone()
            next_reg_ver = int(max_ver_row[0] or 1) + 1
            conn.execute(
                "UPDATE company_regulatory_items SET is_active = 0, updated_at = ? WHERE tenant_id = ? AND company_id = ?",
                (now, tenant_id, company_id),
            )
            reg_items = build_regulatory_checklist(bp["archetype_id"], eff_country)
            for item in reg_items:
                conn.execute(
                    """
                    INSERT INTO company_regulatory_items (
                        item_id, tenant_id, company_id, blueprint_id, jurisdiction, authority,
                        title, requirement_summary, action_type, source_url, checked_on,
                        verification_status, last_fetch_status, last_fetched_at, source_note,
                        version, is_active, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'PENDING_REVIEW', ?, ?)
                    """,
                    (
                        f"reg_{uuid.uuid4().hex[:12]}",
                        tenant_id,
                        company_id,
                        bp["blueprint_id"],
                        eff_country,
                        item["authority"],
                        item["title"],
                        item["requirement_summary"],
                        "INFORM_ONLY",
                        item.get("source_url"),
                        item.get("checked_on"),
                        item.get("verification_status") or "UNVERIFIED_SOURCE",
                        item.get("last_fetch_status"),
                        item.get("last_fetched_at"),
                        item.get("source_note") or "",
                        next_reg_ver,
                        now,
                        now,
                    ),
                )
        conn.execute(
            "UPDATE org_evolution_events SET status = 'APPLIED', blueprint_version = ? WHERE event_id = ? AND tenant_id = ? AND company_id = ?",
            (new_version, event_id, tenant_id, company_id),
        )
        conn.commit()

    return {
        "success": True,
        "event_id": event_id,
        "blueprint_id": bp["blueprint_id"],
        "version": new_version,
        "status": "APPLIED",
        "style_profile": style,
        "adopted_skills": skills,
    }


def list_evolution_events(tenant_id: str, company_id: str) -> List[Dict[str, Any]]:
    ensure_org_builder_schema()
    with db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM org_evolution_events WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT 50",
            (tenant_id, company_id),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["changes"] = json.loads(d.pop("changes_json", "{}") or "{}")
        d["requires_owner_approval"] = bool(d.get("requires_owner_approval"))
        out.append(d)
    return out
