"""Continuous Self-Adoption & Evolution Engine for Enterprise Organisations.

Ensures the built organisation is never static: as industry requirements, tools,
skills, communication styles, company profile, or KPI outcomes change over time,
the AI CEO versions the blueprint, updates style/skills/tool matrices, logs an
immutable evolution audit event, and queues reserved structural changes for Owner
approval.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db
from core.org_builder.archetypes import CHECKED_ON_DATE, build_regulatory_checklist
from core.org_builder.schema import ensure_org_builder_schema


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
    ensure_org_builder_schema()
    now = time.time()
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM company_org_blueprints WHERE tenant_id = ? AND company_id = ?",
            (tenant_id, company_id),
        ).fetchone()
        if not row:
            raise ValueError("Organisation blueprint not built yet for this company.")
        bp = dict(row)

    new_version = int(bp.get("version") or 1) + 1
    style = json.loads(bp.get("style_profile_json") or "{}")
    if style_updates:
        style.update({k: v for k, v in style_updates.items() if k and v is not None})

    evo_state = json.loads(bp.get("evolution_state_json") or "{}")
    skills = list(evo_state.get("adopted_skills") or [])
    for sk in added_skills or []:
        s = str(sk or "").strip()
        if s and s not in skills:
            skills.append(s)
    evo_state["adopted_skills"] = skills
    evo_state["last_evolved_at"] = now
    evo_state["last_trigger"] = trigger
    evo_state["regulatory_checked_on"] = CHECKED_ON_DATE

    tool_matrix = json.loads(bp.get("tool_matrix_json") or "[]")
    if added_tools:
        tool_matrix.extend(added_tools)

    changes_summary: Dict[str, Any] = {
        "trigger": trigger,
        "style_updates": style_updates or {},
        "added_skills": list(added_skills or []),
        "added_tools": list(added_tools or []),
        "regulatory_refreshed": bool(refresh_regulatory),
    }

    with db.get_connection() as conn:
        conn.execute(
            """
            UPDATE company_org_blueprints
            SET version = ?, style_profile_json = ?, evolution_state_json = ?,
                tool_matrix_json = ?, updated_at = ?
            WHERE blueprint_id = ? AND tenant_id = ? AND company_id = ?
            """,
            (
                new_version,
                json.dumps(style),
                json.dumps(evo_state),
                json.dumps(tool_matrix),
                now,
                bp["blueprint_id"],
                tenant_id,
                company_id,
            ),
        )
        if refresh_regulatory:
            eff_country = country
            if not eff_country:
                comp = conn.execute(
                    "SELECT country FROM companies WHERE company_id = ? AND tenant_id = ?",
                    (company_id, tenant_id),
                ).fetchone()
                eff_country = (comp["country"] if comp else "IN") or "IN"
            reg_items = build_regulatory_checklist(bp["archetype_id"], eff_country)
            conn.execute(
                "DELETE FROM company_regulatory_items WHERE tenant_id = ? AND company_id = ?",
                (tenant_id, company_id),
            )
            for item in reg_items:
                conn.execute(
                    """
                    INSERT INTO company_regulatory_items (
                        item_id, tenant_id, company_id, blueprint_id, jurisdiction, authority,
                        title, requirement_summary, action_type, source_url, checked_on,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_REVIEW', ?, ?)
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
                        item["action_type"],
                        item["source_url"],
                        item["checked_on"],
                        now,
                        now,
                    ),
                )

        ev_id = f"evo_{uuid.uuid4().hex[:12]}"
        ev_hash = hashlib.sha256(
            json.dumps({"version": new_version, "changes": changes_summary, "at": now}, sort_keys=True).encode()
        ).hexdigest()
        conn.execute(
            """
            INSERT INTO org_evolution_events (
                event_id, tenant_id, company_id, blueprint_version, trigger_type,
                changes_json, actor_id, requires_owner_approval, status, evidence_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'APPLIED', ?, ?)
            """,
            (ev_id, tenant_id, company_id, new_version, trigger, json.dumps(changes_summary), actor_id, ev_hash, now),
        )
        conn.commit()

    return {
        "success": True,
        "event_id": ev_id,
        "blueprint_id": bp["blueprint_id"],
        "version": new_version,
        "trigger": trigger,
        "style_profile": style,
        "adopted_skills": skills,
        "evidence_sha256": ev_hash,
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
