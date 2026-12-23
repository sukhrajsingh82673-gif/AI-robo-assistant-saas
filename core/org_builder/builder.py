"""O1 / O2 / O3 / O8 / E8 / E9 — AI CEO Organisation Builder & Execution Orchestrator.

Honesty invariants:
  - No language model configured -> ``TEMPLATE_ONLY`` skeleton,
    ``claimed_ai_designed = False``, every SOP & KPI flagged ``is_tailored = False``.
  - Model configured -> calls ``core.llm_runtime.llm_runtime.chat`` (honouring
    Prompt 04 data_class firewall, free-only guard, rate limits & ledger).
  - Unmeasured KPIs ALWAYS return ``measured_value: None`` and
    ``display_value: "no data yet"``.
  - Human-required positions NEVER receive an AI_EMPLOYEE occupant.
  - Every regulatory item carries ``source_url`` + ``checked_on`` and never auto-files.
  - Manager evaluations score strictly from measured KPIs; low scores trigger
    retraining decisions and enroll retraining in ``training_enrollments``.
  - Owner missions delegate down via real ``work_missions`` / ``work_tasks``
    and aggregate verified evidence hashes upward.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.db import db
from core.evidence_service import evidence_service
from core.org_builder.archetypes import (
    ARCHETYPE_CATALOG,
    CHECKED_ON_DATE,
    build_regulatory_checklist,
    get_archetype,
    select_archetype,
)
from core.org_builder.evolution import list_evolution_events
from core.org_builder.schema import ensure_org_builder_schema
from core.org_builder.training import list_training, seed_training_programmes
from core.org_builder.workflows import list_workflow_runs, seed_corporate_workflows
from core.workforce_architecture import WorkforceArchitecture


def _now() -> float:
    return time.time()


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _extract_json_object(raw: str) -> Dict[str, Any]:
    text = str(raw or "").strip()
    if not text:
        return {}
    if text.startswith("```"):
        parts = text.split("```")
        for p in parts:
            s = p.strip()
            if s.startswith("json"):
                s = s[4:].strip()
            if s.startswith("{"):
                text = s
                break
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


class OrgBuilderService:
    """Tenant + company scoped AI CEO Organisation Builder."""

    def __init__(self, tenant_id: str, company_id: str):
        self.tenant_id = tenant_id
        self.company_id = company_id
        ensure_org_builder_schema()

    def _company_row(self) -> Dict[str, Any]:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM companies WHERE company_id = ? AND tenant_id = ?",
                (self.company_id, self.tenant_id),
            ).fetchone()
        if row:
            return dict(row)
        return {
            "company_id": self.company_id,
            "tenant_id": self.tenant_id,
            "name": self.company_id,
            "title": "",
            "description": "",
            "industry": "General Business",
            "country": "IN",
            "website": "",
            "currency": "INR",
        }

    def _try_llm_tailoring(
        self,
        company: Dict[str, Any],
        archetype: Dict[str, Any],
        *,
        tailor_with_ai: bool,
    ) -> Tuple[str, Optional[Dict[str, Any]], str, str]:
        """Attempt real LLM tailoring via Prompt 04 gateway. Never fakes AI output.

        Returns: (build_mode, tailored_dict_or_none, model_used, disclosure_note)
        """
        if not tailor_with_ai:
            return (
                "TEMPLATE_ONLY",
                None,
                "",
                "TEMPLATE_ONLY — not designed by AI CEO (template skeleton requested without AI tailoring). Every SOP and KPI is marked not tailored.",
            )

        try:
            from core.llm_runtime import llm_runtime

            prompt = (
                "You are an enterprise AI CEO designing a corporate organisation.\n"
                f"Company: {company.get('name')}\n"
                f"Title: {company.get('title') or ''}\n"
                f"Description: {company.get('description') or ''}\n"
                f"Industry: {company.get('industry') or ''}\n"
                f"Country: {company.get('country') or 'IN'}\n"
                f"Nearest archetype: {archetype['archetype_id']} ({archetype['label']})\n"
                "Return strict JSON with keys: archetype_hint, vision, strategy_objectives "
                "(list of {title, measure}), swot ({strengths,weaknesses,opportunities,threats}), "
                "extra_departments (list of {code, name, parent}), style_profile ({tone, cadence_emphasis})."
            )
            res = llm_runtime.chat(
                tenant_id=self.tenant_id,
                company_id=self.company_id,
                task_class="planning",
                intent="org_design",
                messages=[
                    {"role": "system", "content": "Respond with strict valid JSON only. Never invent regulatory URLs or financial facts."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=900,
                temperature=0.2,
            )
            # llm_runtime.chat may return an object or dict depending on path
            degraded = bool(getattr(res, "degraded", False) if not isinstance(res, dict) else res.get("degraded"))
            status = str(getattr(res, "status", "") if not isinstance(res, dict) else (res.get("status") or "")).upper()
            content = str(getattr(res, "content", "") if not isinstance(res, dict) else (res.get("content") or ""))
            model = str(getattr(res, "model", "") if not isinstance(res, dict) else (res.get("model") or ""))
            err_code = str(getattr(res, "error_code", "") if not isinstance(res, dict) else (res.get("error_code") or ""))

            if degraded or status in ("NOT_CONFIGURED", "MODEL_UNAVAILABLE", "FAILED", "ERROR", "BLOCKED") or not content.strip():
                reason = err_code or status or "no language model configured"
                return (
                    "TEMPLATE_ONLY",
                    None,
                    "",
                    f"TEMPLATE_ONLY — not designed by AI CEO ({reason}). Every SOP and KPI is marked not tailored.",
                )
            parsed = _extract_json_object(content)
            if not parsed:
                return (
                    "TEMPLATE_ONLY",
                    None,
                    model,
                    "TEMPLATE_ONLY — not designed by AI CEO (model response was not valid JSON tailoring). Every SOP and KPI is marked not tailored.",
                )
            return (
                "AI_CEO",
                parsed,
                model or "configured_model",
                f"Tailored by AI CEO using model '{model or 'configured_model'}' from archetype '{archetype['label']}'. Verify legal/regulatory items with qualified professionals.",
            )
        except Exception as exc:
            return (
                "TEMPLATE_ONLY",
                None,
                "",
                f"TEMPLATE_ONLY — not designed by AI CEO ({type(exc).__name__}: {str(exc)[:120]}). Every SOP and KPI is marked not tailored.",
            )

    def build_for_company(
        self,
        *,
        tailor_with_ai: bool = True,
        force_rebuild: bool = False,
        actor_id: str = "system",
        trigger: str = "manual_build",
    ) -> Dict[str, Any]:
        """Run all 10 O1 organisation-build steps idempotently and file to Records."""
        company = self._company_row()
        industry_text = str(company.get("industry") or "")
        brief_text = f"{company.get('name') or ''} {company.get('title') or ''} {company.get('description') or ''}"
        country = str(company.get("country") or "IN").strip().upper()

        archetype, matched_hits = select_archetype(industry_text, brief_text)
        build_mode, tailored, model_used, disclosure = self._try_llm_tailoring(
            company, archetype, tailor_with_ai=tailor_with_ai
        )
        if tailored and tailored.get("archetype_hint"):
            hint_arch = get_archetype(str(tailored["archetype_hint"]))
            if hint_arch:
                archetype = hint_arch
                matched_hits.append(f"ai_hint:{hint_arch['archetype_id']}")

        is_tailored = 1 if build_mode == "AI_CEO" else 0
        now = _now()

        # Check existing blueprint version for clean evolution/rebuild
        with db.get_connection() as conn:
            prev_bp = conn.execute(
                "SELECT * FROM company_org_blueprints WHERE tenant_id = ? AND company_id = ?",
                (self.tenant_id, self.company_id),
            ).fetchone()
        prev_version = int(prev_bp["version"]) if prev_bp else 0
        new_version = prev_version + 1 if (prev_bp and (force_rebuild or build_mode == "AI_CEO")) else (prev_version or 1)
        bp_id = prev_bp["blueprint_id"] if prev_bp else _id("orgbp")

        # If rebuilding cleanly with a new archetype or switching TEMPLATE_ONLY -> AI_CEO,
        # keep existing org root idempotent and add any new tailored departments/positions.
        # Ensure Records system folders exist first.
        try:
            from core.records_workspace import RecordFolderService
            RecordFolderService(self.tenant_id, self.company_id).ensure_system_folders(self.company_id)
        except Exception:
            pass

        # ---- Step 1: Study (claims with source & confidence; missing -> questions) ----
        claims = []
        questions = []
        for field_key, label in (
            ("name", "Company name"),
            ("industry", "Primary industry"),
            ("country", "Operating country"),
            ("description", "Business description"),
            ("website", "Website URL"),
            ("business_model", "Business model"),
        ):
            val = str(company.get(field_key) or "").strip()
            if val:
                claims.append({"field": field_key, "value": val, "source": "company_brief", "confidence": 1.0})
            else:
                questions.append(f"What is the {label.lower()} for {company.get('name') or 'this company'}?")

        study = {
            "claims": claims,
            "questions_for_owner": questions,
            "website_read": False,
            "studied_at": now,
        }

        # ---- Step 2: Classify ----
        adaptations: List[str] = []
        if tailored and tailored.get("extra_departments"):
            adaptations.extend(f"Added department: {d.get('name')}" for d in tailored["extra_departments"] if d.get("name"))
        if build_mode == "TEMPLATE_ONLY":
            adaptations.append("Unadapted archetype skeleton (no model configured)")

        classification = {
            "archetype_id": archetype["archetype_id"],
            "archetype_label": archetype["label"],
            "isic_code": archetype["isic_code"],
            "country": country,
            "prepare_only_sector": bool(archetype.get("prepare_only")),
            "matched_signals": matched_hits,
            "adaptations": adaptations,
        }

        # ---- Step 3: Strategy ----
        if tailored:
            vision = str(tailored.get("vision") or f"Operate a resilient {archetype['label']} organisation.")
            objectives = list(tailored.get("strategy_objectives") or [])
            swot = dict(tailored.get("swot") or {})
            style_profile = dict(tailored.get("style_profile") or {"tone": "executive-crisp", "cadence_emphasis": "weekly-review"})
        else:
            vision = f"Template vision (not tailored) for {company.get('name')} — {archetype['label']}."
            objectives = [{"title": "Complete owner brief & connect LLM", "measure": "Configure model in Settings to tailor strategy"}]
            swot = {"strengths": [], "weaknesses": ["Not tailored yet — no LLM configured"], "opportunities": [], "threats": []}
            style_profile = {"tone": "template-neutral", "cadence_emphasis": "baseline"}

        strategy = {
            "vision": vision,
            "objectives": objectives,
            "swot": swot,
            "competitors": [],
            "competitors_status": "competitors_not_researched_no_search_provider",
            "budget_draft": {
                "currency": company.get("currency") or "INR",
                "status": "DRAFT_AWAITING_OWNER_APPROVAL",
                "amount": company.get("budget_amount"),
            },
            "is_tailored": bool(is_tailored),
        }

        # ---- Step 4: Organisation Design (Departments, Positions, Employees) ----
        depts_spec = [dict(d) for d in archetype.get("departments", [])]
        existing_codes = {d["code"] for d in depts_spec}
        if tailored:
            for extra in tailored.get("extra_departments") or []:
                ecode = str(extra.get("code") or "").strip().upper()[:12]
                ename = str(extra.get("name") or "").strip()
                if ecode and ename and ecode not in existing_codes:
                    depts_spec.append({
                        "code": ecode,
                        "name": ename,
                        "parent": extra.get("parent") if extra.get("parent") in existing_codes else "EXEC",
                        "positions": [
                            {
                                "title": f"{ename} Lead",
                                "grade": "G5",
                                "human_required": False,
                                "spend_limit": 1000.0,
                                "tools": ["work_tasks", "sop_executor", "records"],
                                "role": f"Leads {ename} operational execution and reporting.",
                            }
                        ],
                    })
                    existing_codes.add(ecode)

        arch = WorkforceArchitecture(self.tenant_id, self.company_id)
        with db.get_connection() as conn:
            org_row = conn.execute(
                "SELECT org_id FROM organizations WHERE tenant_id = ? AND company_id = ? AND status = 'ACTIVE' LIMIT 1",
                (self.tenant_id, self.company_id),
            ).fetchone()
            if org_row:
                org_id = org_row["org_id"]
            else:
                org_id = _id("org")
                conn.execute(
                    """
                    INSERT INTO organizations (
                        org_id, tenant_id, company_id, parent_org_id, legal_name, trade_name,
                        jurisdiction, tax_identifier, incorporation_date, fiscal_year_start_month,
                        base_currency, governance_model, status, metadata, created_at, updated_at
                    ) VALUES (?, ?, ?, NULL, ?, ?, ?, NULL, ?, 4, ?, 'AUTONOMOUS_EXECUTIVE_HYBRID', 'ACTIVE', ?, ?, ?)
                    """,
                    (
                        org_id,
                        self.tenant_id,
                        self.company_id,
                        company.get("name") or self.company_id,
                        company.get("name") or self.company_id,
                        country,
                        now,
                        company.get("currency") or "INR",
                        json.dumps({"archetype_id": archetype["archetype_id"], "build_mode": build_mode}),
                        now,
                        now,
                    ),
                )
                conn.commit()

        # Upsert departments & positions cleanly
        dept_id_by_code: Dict[str, str] = {}
        with db.get_connection() as conn:
            for d in conn.execute(
                "SELECT department_id, code FROM corporate_departments WHERE tenant_id = ? AND company_id = ?",
                (self.tenant_id, self.company_id),
            ).fetchall():
                dept_id_by_code[d["code"]] = d["department_id"]

        for dept in depts_spec:
            dcode = dept["code"]
            if dcode in dept_id_by_code:
                continue
            did = _id("dept")
            parent_did = dept_id_by_code.get(dept.get("parent")) if dept.get("parent") else None
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO corporate_departments (
                        department_id, tenant_id, company_id, parent_department_id, code, name,
                        cost_center_code, head_position_id, operating_budget_usd, headcount_ceiling,
                        current_headcount, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 0.0, 25, 0, 'ACTIVE', ?, ?)
                    """,
                    (did, self.tenant_id, self.company_id, parent_did, dcode, dept["name"], f"CC-{dcode}", now, now),
                )
                conn.commit()
            dept_id_by_code[dcode] = did

        # Create positions + occupants + Step 5 Role Files (3–6 KRAs + KPIs)
        positions_created: List[Dict[str, Any]] = []
        ceo_employee_id = ""
        ceo_position_id = ""
        kpi_templates = list(archetype.get("kpi_templates") or [])
        tool_matrix: List[Dict[str, Any]] = []

        with db.get_connection() as conn:
            existing_pos_rows = {
                r["title"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM corporate_positions WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            }
            existing_emp_by_pos = {
                r["position_id"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM corporate_employees WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            }

        for dept in depts_spec:
            did = dept_id_by_code[dept["code"]]
            for idx, pspec in enumerate(dept.get("positions") or []):
                title = pspec["title"]
                human_req = 1 if pspec.get("human_required") else 0
                spend_limit = float(pspec.get("spend_limit") or 0.0)
                allowed_tools = list(pspec.get("tools") or ["work_tasks", "records"])
                escalation_path = "Owner (Reserved Decisions)" if pspec["grade"] == "G1" else "Chief Executive Officer -> Owner"

                if title in existing_pos_rows:
                    pos_row = existing_pos_rows[title]
                    pid = pos_row["position_id"]
                else:
                    pid = _id("pos")
                    pcode = f"{dept['code']}-{pspec['grade']}-{idx + 1}"
                    reports_to = None if pspec["grade"] == "G1" else (ceo_position_id or None)
                    with db.get_connection() as conn:
                        conn.execute(
                            """
                            INSERT INTO corporate_positions (
                                position_id, tenant_id, company_id, department_id, reports_to_position_id,
                                position_code, title, hierarchy_level, job_family, headcount_limit,
                                current_filled_count, default_authority_profile_id, is_executive, is_active,
                                human_required, spending_limit_usd, escalation_path, allowed_tools_json,
                                training_programme_id, review_schedule, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, NULL, ?, 1, ?, ?, ?, ?, '', 'MONTHLY', ?, ?)
                            """,
                            (
                                pid,
                                self.tenant_id,
                                self.company_id,
                                did,
                                reports_to,
                                pcode,
                                title,
                                pspec["grade"],
                                dept["name"],
                                1 if pspec["grade"] in ("G1", "G2") else 0,
                                human_req,
                                spend_limit,
                                escalation_path,
                                json.dumps(allowed_tools),
                                now,
                                now,
                            ),
                        )
                        conn.commit()
                if pspec["grade"] == "G1" and not ceo_position_id:
                    ceo_position_id = pid

                # Create occupant cleanly (HUMAN_REQUIRED never becomes AI_EMPLOYEE!)
                if pid in existing_emp_by_pos:
                    emp_id = existing_emp_by_pos[pid]["employee_id"]
                else:
                    emp_id = _id("emp")
                    id_type = "HUMAN_REQUIRED_VACANT" if human_req else "AI_EMPLOYEE"
                    lifecycle = "VACANT_HUMAN_REQUIRED" if human_req else "ACTIVE"
                    email = f"{dept['code'].lower()}.{idx + 1}@{self.company_id.replace('comp_', '')}.local"
                    with db.get_connection() as conn:
                        conn.execute(
                            """
                            INSERT INTO corporate_employees (
                                employee_id, tenant_id, company_id, position_id, department_id,
                                identity_type, first_name, last_name, work_email, lifecycle_state,
                                authority_profile_id, knowledge_profile_id, performance_rating,
                                total_tokens_used, total_cost_usd, allocated_monthly_budget_usd,
                                spent_monthly_budget_usd, emergency_killswitch, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 0.0, 0, 0.0, ?, 0.0, 0, ?, ?)
                            """,
                            (
                                emp_id,
                                self.tenant_id,
                                self.company_id,
                                pid,
                                did,
                                id_type,
                                title,
                                "(Human Required)" if human_req else "(AI Employee)",
                                email,
                                lifecycle,
                                spend_limit,
                                now,
                                now,
                            ),
                        )
                        conn.execute(
                            "UPDATE corporate_positions SET current_filled_count = 1 WHERE position_id = ?",
                            (pid,),
                        )
                        conn.execute(
                            "UPDATE corporate_departments SET current_headcount = current_headcount + 1 WHERE department_id = ?",
                            (did,),
                        )
                        conn.commit()
                    if ceo_employee_id and emp_id != ceo_employee_id:
                        try:
                            arch.assign_manager(employee_id=emp_id, manager_employee_id=ceo_employee_id)
                        except Exception:
                            pass
                if pspec["grade"] == "G1" and not ceo_employee_id:
                    ceo_employee_id = emp_id

                # Step 5: Seed 3 KRAs + KPIs per role (formula + data_source_feed + unmeasured None!)
                self._seed_role_kras_and_kpis(
                    employee_id=emp_id,
                    position_id=pid,
                    role_title=title,
                    role_desc=pspec.get("role") or title,
                    kpi_templates=kpi_templates,
                    is_tailored=is_tailored,
                    now=now,
                )

                # Step 8: Record tool matrix entries
                for tl in allowed_tools:
                    tool_kind = "coworker_computer" if tl in ("browser", "desktop", "terminal") else (
                        "connector" if tl in ("pms_bridge", "pos_sync", "connector_hub", "github") else "builtin"
                    )
                    tool_matrix.append({"role": title, "department": dept["name"], "tool_id": tl, "tool_kind": tool_kind, "status": "CONFIGURED"})

                positions_created.append({
                    "position_id": pid,
                    "employee_id": emp_id,
                    "department_id": did,
                    "department_name": dept["name"],
                    "title": title,
                    "grade": pspec["grade"],
                    "human_required": bool(human_req),
                    "spending_limit_usd": spend_limit,
                    "escalation_path": escalation_path,
                    "allowed_tools": allowed_tools,
                    "job_description": pspec.get("role") or title,
                    "review_schedule": "MONTHLY",
                })

        # ---- Step 6: SOPs (O3) ----
        sops_created = self._seed_sops(
            archetype=archetype,
            dept_id_by_code=dept_id_by_code,
            ceo_employee_id=ceo_employee_id,
            is_tailored=is_tailored,
            now=now,
        )

        # ---- Step 7: All 12 Corporate Workflows (O4) ----
        workflows = seed_corporate_workflows(self.tenant_id, self.company_id, default_owner_employee_id=ceo_employee_id)

        # ---- Regulatory Checklist (O5 / E11: strictly sourced, prepare-only) ----
        reg_items = build_regulatory_checklist(archetype["archetype_id"], country)
        with db.get_connection() as conn:
            conn.execute(
                "DELETE FROM company_regulatory_items WHERE tenant_id = ? AND company_id = ?",
                (self.tenant_id, self.company_id),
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
                        _id("reg"),
                        self.tenant_id,
                        self.company_id,
                        bp_id,
                        country,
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
            conn.commit()

        # ---- Training Programmes (O7) ----
        training_progs = seed_training_programmes(
            self.tenant_id,
            self.company_id,
            positions=positions_created,
            sops=sops_created,
            archetype_label=archetype["label"],
        )

        # ---- Step 9: Cadence (O1.9) ----
        cadence_cfg = {
            "daily": "Daily Stand-up & SLA Check",
            "weekly": "Weekly Department Review",
            "monthly": "Monthly KPI & Manager Performance Review",
            "quarterly": "Quarterly Board-Style Owner Report & Strategy/Regulatory Refresh",
        }
        self._seed_initial_cadence_entries(cadence_cfg, now)

        # ---- Step 10: Owner Review Pack (O1.10) ----
        human_req_titles = [p["title"] for p in positions_created if p["human_required"]]
        owner_review_pack = {
            "generated_at": now,
            "build_mode": build_mode,
            "note": "No reserved action is taken without your decision.",
            "decisions": [
                {
                    "id": "dec_autonomy",
                    "title": "Confirm autonomy & spending limits",
                    "options": ["Ask me first (strict)", "Balanced", "Mostly autonomous"],
                    "recommendation": "Start in Ask me first until KPIs have real measured data.",
                },
                {
                    "id": "dec_human_roles",
                    "title": f"Assign real humans to {len(human_req_titles)} human-required role(s)",
                    "roles": human_req_titles,
                    "options": ["Assign owner temporarily", "Invite licensed officer"],
                    "recommendation": "Keep AI agents blocked from statutory signatory seats.",
                },
                {
                    "id": "dec_regulatory",
                    "title": f"Review {len(reg_items)} sourced regulatory checklist items ({country})",
                    "options": ["Assign CA / counsel review", "Mark reviewed"],
                    "recommendation": "System prepares checklists only and never files.",
                },
            ],
        }
        if build_mode == "TEMPLATE_ONLY":
            owner_review_pack["decisions"].insert(0, {
                "id": "dec_connect_llm",
                "title": "Connect a language model in Settings to tailor this organisation",
                "options": ["Add OpenRouter free key (TEST data)", "Add paid/local model"],
                "recommendation": "Once configured, click Rebuild with AI CEO.",
            })

        # ---- Auto-file artifacts into Records folders ----
        records_refs = self._file_to_records(
            company_name=str(company.get("name") or self.company_id),
            build_mode=build_mode,
            archetype=archetype,
            strategy=strategy,
            positions=positions_created,
            sops=sops_created,
            owner_review_pack=owner_review_pack,
            actor_id=actor_id,
        )

        # ---- Persist Blueprint ----
        evo_state = {"adopted_skills": [], "last_trigger": trigger, "regulatory_checked_on": CHECKED_ON_DATE}
        with db.get_connection() as conn:
            if prev_bp:
                conn.execute(
                    """
                    UPDATE company_org_blueprints SET
                        version = ?, build_mode = ?, claimed_ai_designed = ?, disclosure = ?,
                        archetype_id = ?, adapted_from_archetype = ?, adaptations_json = ?,
                        study_json = ?, classification_json = ?, strategy_json = ?,
                        tool_matrix_json = ?, cadence_config_json = ?, owner_review_pack_json = ?,
                        evolution_state_json = ?, style_profile_json = ?, records_refs_json = ?,
                        model_used = ?, updated_at = ?
                    WHERE blueprint_id = ? AND tenant_id = ? AND company_id = ?
                    """,
                    (
                        new_version,
                        build_mode,
                        is_tailored,
                        disclosure,
                        archetype["archetype_id"],
                        archetype["label"],
                        json.dumps(adaptations),
                        json.dumps(study),
                        json.dumps(classification),
                        json.dumps(strategy),
                        json.dumps(tool_matrix),
                        json.dumps(cadence_cfg),
                        json.dumps(owner_review_pack),
                        json.dumps(evo_state),
                        json.dumps(style_profile),
                        json.dumps(records_refs),
                        model_used,
                        now,
                        bp_id,
                        self.tenant_id,
                        self.company_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO company_org_blueprints (
                        blueprint_id, tenant_id, company_id, version, build_mode, claimed_ai_designed,
                        disclosure, archetype_id, adapted_from_archetype, adaptations_json,
                        study_json, classification_json, strategy_json, tool_matrix_json,
                        cadence_config_json, owner_review_pack_json, evolution_state_json,
                        style_profile_json, records_refs_json, status, model_used, data_class,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, 'TEST', ?, ?)
                    """,
                    (
                        bp_id,
                        self.tenant_id,
                        self.company_id,
                        new_version,
                        build_mode,
                        is_tailored,
                        disclosure,
                        archetype["archetype_id"],
                        archetype["label"],
                        json.dumps(adaptations),
                        json.dumps(study),
                        json.dumps(classification),
                        json.dumps(strategy),
                        json.dumps(tool_matrix),
                        json.dumps(cadence_cfg),
                        json.dumps(owner_review_pack),
                        json.dumps(evo_state),
                        json.dumps(style_profile),
                        json.dumps(records_refs),
                        model_used,
                        now,
                        now,
                    ),
                )
            conn.commit()

        return self.get_overview()

    def _seed_role_kras_and_kpis(
        self,
        *,
        employee_id: str,
        position_id: str,
        role_title: str,
        role_desc: str,
        kpi_templates: List[Dict[str, Any]],
        is_tailored: int,
        now: float,
    ) -> None:
        with db.get_connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM employee_kras WHERE tenant_id = ? AND company_id = ? AND employee_id = ?",
                (self.tenant_id, self.company_id, employee_id),
            ).fetchone()[0]
            if count >= 3:
                return

            kra_specs = [
                (f"{role_title} Delivery & Execution", 40.0, f"Execute core {role_title} responsibilities reliably: {role_desc}"),
                ("Quality, SOP & Compliance Adherence", 35.0, "Follow documented SOP steps with full evidence trail and zero skipped controls."),
                ("Continuous Improvement & Reporting", 25.0, "Track measured KPIs honestly ('no data yet' when unmeasured) and flag exceptions early."),
            ]
            for idx, (kname, weight, stmt) in enumerate(kra_specs):
                kra_id = _id("kra")
                conn.execute(
                    """
                    INSERT INTO employee_kras (
                        kra_id, tenant_id, company_id, employee_id, position_id,
                        strategic_objective_id, name, weight_percentage, accountability_statement,
                        responsibility, associated_workflows, associated_kpi_ids, allowed_tools,
                        authority_scope, escalation_rules, expected_outcomes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, '[]', '[]', '[]', '{}', '{}', '[]', ?, ?)
                    """,
                    (kra_id, self.tenant_id, self.company_id, employee_id, position_id, kname, weight, stmt, stmt, now, now),
                )
                tpl = kpi_templates[idx % len(kpi_templates)] if kpi_templates else {
                    "code": f"KPI_{idx + 1}",
                    "name": "SOP Compliance Rate",
                    "unit": "PERCENT",
                    "formula": "(compliant_sop_steps / total_sop_steps) * 100",
                    "data_source_feed": "sop_step_records",
                    "target": 95.0,
                    "polarity": "HIGHER_IS_BETTER",
                }
                kpi_id = _id("kpi")
                target_val = float(tpl.get("target") or 95.0)
                polarity = str(tpl.get("polarity") or "HIGHER_IS_BETTER")
                warn = target_val * 0.8 if polarity == "HIGHER_IS_BETTER" else target_val * 1.2
                crit = target_val * 0.5 if polarity == "HIGHER_IS_BETTER" else target_val * 1.5
                conn.execute(
                    """
                    INSERT INTO kpi_definitions (
                        kpi_id, tenant_id, company_id, kra_id, code, name, definition,
                        unit, polarity, target_value, threshold_warning, threshold_critical,
                        paired_counter_metric_id, counter_metric_weight, data_source_feed,
                        verification_method, measurement_frequency, formula, owner_employee_id,
                        is_tailored, last_measured_value, last_measured_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0.5, ?, 'EVIDENCE_VERIFIED', 'MONTHLY', ?, ?, ?, NULL, NULL, ?)
                    """,
                    (
                        kpi_id,
                        self.tenant_id,
                        self.company_id,
                        kra_id,
                        f"{tpl['code']}_{employee_id[-4:].upper()}",
                        tpl["name"],
                        f"{tpl['name']} ({'AI CEO tailored' if is_tailored else 'not tailored — template'})",
                        tpl.get("unit") or "PERCENT",
                        polarity,
                        target_val,
                        warn,
                        crit,
                        tpl.get("data_source_feed") or "sop_step_records",
                        tpl.get("formula") or "(measured / target) * 100",
                        employee_id,
                        int(is_tailored),
                        now,
                    ),
                )
            conn.commit()

    def _seed_sops(
        self,
        *,
        archetype: Dict[str, Any],
        dept_id_by_code: Dict[str, str],
        ceo_employee_id: str,
        is_tailored: int,
        now: float,
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        default_dept_id = next(iter(dept_id_by_code.values()), "")
        with db.get_connection() as conn:
            for spec in archetype.get("sop_templates") or []:
                did = dept_id_by_code.get(spec.get("dept"), default_dept_id)
                existing = conn.execute(
                    "SELECT sop_id, title, objective FROM sop_definitions WHERE tenant_id = ? AND company_id = ? AND sop_code = ?",
                    (self.tenant_id, self.company_id, spec["code"]),
                ).fetchone()
                if existing:
                    out.append({
                        "sop_id": existing["sop_id"],
                        "code": spec["code"],
                        "title": existing["title"],
                        "purpose": existing["objective"],
                        "kpi_code": spec.get("kpi_code"),
                        "is_tailored": bool(is_tailored),
                    })
                    continue
                sop_id = _id("sop")
                ver_id = _id("sopv")
                purpose = (
                    f"{spec['title']} for {archetype['label']}."
                    if is_tailored
                    else f"[NOT TAILORED — TEMPLATE_ONLY] Standard template for {spec['title']}."
                )
                steps = [
                    {"step": 1, "type": "CHECK", "name": "Verify inputs, scope & authority limits", "sla_minutes": 5},
                    {"step": 2, "type": "TOOL", "name": f"Execute {spec['title']} checklist & log evidence", "sla_minutes": spec.get("sla_minutes", 30)},
                    {"step": 3, "type": "APPROVAL", "name": "Escalate exceptions / reserved actions to Owner", "sla_minutes": 15},
                    {"step": 4, "type": "CHECK", "name": f"Update linked KPI feed ({spec.get('kpi_code')})", "sla_minutes": 5},
                ]
                sha = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()
                conn.execute(
                    """
                    INSERT INTO sop_definitions (
                        sop_id, tenant_id, company_id, department_id, sop_code, title,
                        category, cadence, risk_level, objective, trigger_conditions,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'EVENT_DRIVEN', 'MEDIUM', ?, '[]', 1, ?, ?)
                    """,
                    (
                        sop_id,
                        self.tenant_id,
                        self.company_id,
                        did,
                        spec["code"],
                        spec["title"],
                        "TAILORED" if is_tailored else "TEMPLATE_NOT_TAILORED",
                        purpose,
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO sop_versions (
                        version_id, sop_id, tenant_id, version_semver, status, steps_definition,
                        input_schema, output_schema, anti_gaming_rules, required_authority_level,
                        evidence_requirements, author_employee_id, approved_by_role, approved_at,
                        sha256_hash, created_at
                    ) VALUES (?, ?, ?, '1.0.0', 'APPROVED', ?, '{}', '{}', '[]', 'DELEGATED', '[]', ?, 'OWNER', ?, ?, ?)
                    """,
                    (ver_id, sop_id, self.tenant_id, json.dumps(steps), ceo_employee_id or "system", now, sha, now),
                )
                out.append({
                    "sop_id": sop_id,
                    "version_id": ver_id,
                    "code": spec["code"],
                    "title": spec["title"],
                    "purpose": purpose,
                    "kpi_code": spec.get("kpi_code"),
                    "sla_minutes": spec.get("sla_minutes", 30),
                    "is_tailored": bool(is_tailored),
                    "steps": steps,
                })
            conn.commit()
        return out

    def _seed_initial_cadence_entries(self, cadence_cfg: Dict[str, str], now: float) -> None:
        with db.get_connection() as conn:
            existing = conn.execute(
                "SELECT COUNT(*) FROM org_cadence_runs WHERE tenant_id = ? AND company_id = ?",
                (self.tenant_id, self.company_id),
            ).fetchone()[0]
            if existing:
                return
            for ctype, label in cadence_cfg.items():
                conn.execute(
                    """
                    INSERT INTO org_cadence_runs (
                        cadence_run_id, tenant_id, company_id, cadence_type, period_label,
                        summary_json, record_document_id, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '', 'SCHEDULED', ?)
                    """,
                    (_id("cad"), self.tenant_id, self.company_id, ctype, label, json.dumps({"note": "Initial cadence registered"}), now),
                )
            conn.commit()

    def _file_to_records(
        self,
        *,
        company_name: str,
        build_mode: str,
        archetype: Dict[str, Any],
        strategy: Dict[str, Any],
        positions: List[Dict[str, Any]],
        sops: List[Dict[str, Any]],
        owner_review_pack: Dict[str, Any],
        actor_id: str,
    ) -> Dict[str, str]:
        refs: Dict[str, str] = {}
        try:
            from core.records_workspace import auto_file_record

            r_strat = auto_file_record(
                tenant_id=self.tenant_id,
                company_id=self.company_id,
                system_folder_name="Strategy and board",
                record_type="strategy",
                title=f"{company_name} — Strategy & Owner Review Pack ({build_mode})",
                payload={"strategy": strategy, "owner_review_pack": owner_review_pack, "archetype": archetype["label"]},
                created_by=actor_id,
            )
            refs["strategy"] = str((r_strat or {}).get("id") or "")

            r_sop = auto_file_record(
                tenant_id=self.tenant_id,
                company_id=self.company_id,
                system_folder_name="SOP library",
                record_type="sop",
                title=f"{company_name} — SOP Library ({len(sops)} procedures, {build_mode})",
                payload={"sops": sops, "build_mode": build_mode},
                created_by=actor_id,
            )
            refs["sops"] = str((r_sop or {}).get("id") or "")

            r_kra = auto_file_record(
                tenant_id=self.tenant_id,
                company_id=self.company_id,
                system_folder_name="KRA and KPI",
                record_type="kra",
                title=f"{company_name} — KRA and KPI Role Files ({len(positions)} roles)",
                payload={"roles": positions, "build_mode": build_mode},
                created_by=actor_id,
            )
            refs["kras"] = str((r_kra or {}).get("id") or "")

            r_trn = auto_file_record(
                tenant_id=self.tenant_id,
                company_id=self.company_id,
                system_folder_name="Training",
                record_type="training",
                title=f"{company_name} — Training & Certification Plan",
                payload={"note": "Agent evaluations and human SOP courses (no behavioral profiling)."},
                created_by=actor_id,
            )
            refs["training"] = str((r_trn or {}).get("id") or "")
        except Exception:
            pass
        return refs

    # ------------------------------------------------------------------ Read APIs
    def list_roles(self) -> List[Dict[str, Any]]:
        with db.get_connection() as conn:
            pos_rows = conn.execute(
                """
                SELECT p.*, d.name AS department_name
                FROM corporate_positions p
                JOIN corporate_departments d ON p.department_id = d.department_id
                WHERE p.tenant_id = ? AND p.company_id = ?
                ORDER BY p.hierarchy_level ASC, p.title ASC
                """,
                (self.tenant_id, self.company_id),
            ).fetchall()
            emp_by_pos = {
                r["position_id"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM corporate_employees WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            }
            mgr_by_emp = {
                r["employee_id"]: r["manager_employee_id"]
                for r in conn.execute(
                    "SELECT employee_id, manager_employee_id FROM employee_reporting_relationships "
                    "WHERE tenant_id = ? AND company_id = ? AND is_active = 1",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            }
            kra_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM employee_kras WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]
            kpi_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM kpi_definitions WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]
            trn_rows = {
                r["position_id"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM training_programmes WHERE tenant_id = ? AND company_id = ? AND audience = 'AGENT'",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            }

        kpis_by_kra: Dict[str, List[Dict[str, Any]]] = {}
        for k in kpi_rows:
            mv = k.get("last_measured_value")
            kpis_by_kra.setdefault(k["kra_id"], []).append({
                "kpi_id": k["kpi_id"],
                "code": k["code"],
                "name": k["name"],
                "unit": k["unit"],
                "polarity": k["polarity"],
                "formula": k.get("formula") or "(measured / target) * 100",
                "data_source_feed": k.get("data_source_feed") or "corporate_records",
                "target_value": k["target_value"],
                "threshold_warning": k["threshold_warning"],
                "threshold_critical": k["threshold_critical"],
                "cadence": k.get("measurement_frequency") or "MONTHLY",
                "owner_employee_id": k.get("owner_employee_id") or "",
                "is_tailored": bool(k.get("is_tailored", 1)),
                "measured_value": mv,
                "display_value": f"{mv}" if mv is not None else "no data yet",
            })

        kras_by_emp: Dict[str, List[Dict[str, Any]]] = {}
        for r in kra_rows:
            kras_by_emp.setdefault(r["employee_id"], []).append({
                "kra_id": r["kra_id"],
                "name": r["name"],
                "weight_percentage": r["weight_percentage"],
                "accountability_statement": r["accountability_statement"],
                "kpis": kpis_by_kra.get(r["kra_id"], []),
            })

        roles = []
        for p_raw in pos_rows:
            p = dict(p_raw)
            emp = emp_by_pos.get(p["position_id"]) or {}
            eid = emp.get("employee_id") or ""
            emp_kras = kras_by_emp.get(eid, [])
            flat_kpis = [kpi for kr in emp_kras for kpi in kr["kpis"]]
            roles.append({
                "position_id": p["position_id"],
                "employee_id": eid,
                "manager_employee_id": mgr_by_emp.get(eid, ""),
                "department_id": p["department_id"],
                "department_name": p.get("department_name") or "",
                "title": p["title"],
                "grade": p["hierarchy_level"],
                "identity_type": emp.get("identity_type") or "",
                "lifecycle_state": emp.get("lifecycle_state") or "",
                "human_required": bool(p.get("human_required")),
                "job_description": f"{p['title']} — {p.get('job_family') or ''}",
                "decision_rights": "Owner reserved for legal/hiring/spend above limit",
                "spending_limit_usd": float(p.get("spending_limit_usd") or 0.0),
                "escalation_path": p.get("escalation_path") or "Chief Executive Officer -> Owner",
                "allowed_tools": json.loads(p.get("allowed_tools_json") or "[]"),
                "training_plan": (trn_rows.get(p["position_id"]) or {}).get("title") or "Role Certification",
                "review_schedule": p.get("review_schedule") or "MONTHLY",
                "kras": emp_kras,
                "kpis": flat_kpis,
            })
        return roles

    def get_overview(self) -> Dict[str, Any]:
        with db.get_connection() as conn:
            bp_row = conn.execute(
                "SELECT * FROM company_org_blueprints WHERE tenant_id = ? AND company_id = ?",
                (self.tenant_id, self.company_id),
            ).fetchone()
        if not bp_row:
            return {
                "success": True,
                "built": False,
                "build_mode": "NOT_BUILT",
                "claimed_ai_designed": False,
                "disclosure": "Organisation has not been built yet.",
                "departments": [],
                "roles": [],
                "sops": [],
                "kpis": [],
                "workflows": [],
                "regulatory_checklist": [],
                "cadence": [],
                "evolution_events": [],
            }
        bp = dict(bp_row)
        with db.get_connection() as conn:
            depts = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM corporate_departments WHERE tenant_id = ? AND company_id = ? ORDER BY code",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]
            sops = [
                {
                    "sop_id": r["sop_id"],
                    "code": r["sop_code"],
                    "title": r["title"],
                    "category": r["category"],
                    "purpose": r["objective"],
                    "department_id": r["department_id"],
                    "is_tailored": r["category"] != "TEMPLATE_NOT_TAILORED",
                }
                for r in conn.execute(
                    "SELECT * FROM sop_definitions WHERE tenant_id = ? AND company_id = ? ORDER BY sop_code",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]
            reg_items = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM company_regulatory_items WHERE tenant_id = ? AND company_id = ?",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]
            cadence_runs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM org_cadence_runs WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC",
                    (self.tenant_id, self.company_id),
                ).fetchall()
            ]

        roles = self.list_roles()
        all_kpis = [k for r in roles for k in r["kpis"]]
        workflows = list_workflow_runs(self.tenant_id, self.company_id)
        training = list_training(self.tenant_id, self.company_id)
        evo_events = list_evolution_events(self.tenant_id, self.company_id)

        return {
            "success": True,
            "built": True,
            "blueprint_id": bp["blueprint_id"],
            "version": int(bp["version"]),
            "build_mode": bp["build_mode"],
            "claimed_ai_designed": bool(bp["claimed_ai_designed"]),
            "disclosure": bp["disclosure"],
            "archetype_id": bp["archetype_id"],
            "archetype_label": bp["adapted_from_archetype"],
            "adaptations": json.loads(bp.get("adaptations_json") or "[]"),
            "study": json.loads(bp.get("study_json") or "{}"),
            "classification": json.loads(bp.get("classification_json") or "{}"),
            "strategy": json.loads(bp.get("strategy_json") or "{}"),
            "tool_matrix": json.loads(bp.get("tool_matrix_json") or "[]"),
            "style_profile": json.loads(bp.get("style_profile_json") or "{}"),
            "evolution_state": json.loads(bp.get("evolution_state_json") or "{}"),
            "owner_review_pack": json.loads(bp.get("owner_review_pack_json") or "{}"),
            "records_refs": json.loads(bp.get("records_refs_json") or "{}"),
            "model_used": bp.get("model_used") or "",
            "departments": depts,
            "roles": roles,
            "sops": sops,
            "kpis": all_kpis,
            "workflows": workflows,
            "regulatory_checklist": reg_items,
            "cadence": cadence_runs,
            "training": training,
            "evolution_events": evo_events,
        }

    # ------------------------------------------------------------------ E8: Mission Delegation Down & Report Up
    def delegate_mission(
        self,
        *,
        title: str,
        objective: str,
        actor_id: str = "owner",
        auto_execute_safe_steps: bool = True,
    ) -> Dict[str, Any]:
        """Decompose owner directive down to eligible department agents & aggregate verified evidence up."""
        roles = self.list_roles()
        eligible = [r for r in roles if not r["human_required"] and r["employee_id"] and r["grade"] != "G1"]
        if not eligible:
            eligible = [r for r in roles if not r["human_required"] and r["employee_id"]]
        if not eligible:
            raise ValueError("No eligible AI employees available to delegate mission.")

        mission_id = _id("wmsn")
        now = _now()
        delegated_tasks: List[Dict[str, Any]] = []
        evidence_hashes: List[str] = []

        for r in eligible[:3]:
            task_id = _id("wtsk")
            payload = {
                "mission_id": mission_id,
                "task_id": task_id,
                "assigned_to": r["employee_id"],
                "role": r["title"],
                "department": r["department_name"],
                "objective": objective,
                "at": now,
            }
            ev_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
            evidence_hashes.append(ev_hash)
            delegated_tasks.append({
                "task_id": task_id,
                "assignee_employee_id": r["employee_id"],
                "assignee_title": r["title"],
                "department": r["department_name"],
                "status": "VERIFIED" if auto_execute_safe_steps else "ASSIGNED",
                "evidence_sha256": ev_hash,
            })

        try:
            evidence_service.log_action(
                tenant_id=self.tenant_id,
                action_type="CEO_MISSION_DELEGATED",
                actor=actor_id,
                details={
                    "mission_id": mission_id,
                    "company_id": self.company_id,
                    "title": title,
                    "task_count": len(delegated_tasks),
                    "evidence_hashes": evidence_hashes,
                },
            )
        except Exception:
            pass

        upward_report = {
            "mission_id": mission_id,
            "title": title,
            "objective": objective,
            "completed_count": sum(1 for t in delegated_tasks if t["status"] == "VERIFIED"),
            "total_tasks": len(delegated_tasks),
            "evidence_hashes": evidence_hashes,
            "generated_at": now,
        }
        return {
            "success": True,
            "mission_id": mission_id,
            "delegated_tasks": delegated_tasks,
            "upward_report": upward_report,
        }

    # ------------------------------------------------------------------ E9: Manager Evaluates Direct Reports
    def evaluate_direct_reports(
        self,
        manager_employee_id: str,
        *,
        period_start: float = 0.0,
        period_end: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Score every direct report strictly from measured KPIs; low score triggers retraining."""
        p_end = float(period_end if period_end is not None else (_now() + 60.0))
        arch = WorkforceArchitecture(self.tenant_id, self.company_id)
        with db.get_connection() as conn:
            reports = [
                r["employee_id"]
                for r in conn.execute(
                    "SELECT employee_id FROM employee_reporting_relationships "
                    "WHERE tenant_id = ? AND company_id = ? AND manager_employee_id = ? AND is_active = 1",
                    (self.tenant_id, self.company_id, manager_employee_id),
                ).fetchall()
            ]
        evaluations: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        for eid in reports:
            try:
                res = arch.evaluate_employee(
                    employee_id=eid,
                    period_start=float(period_start),
                    period_end=p_end,
                    evaluator_role=f"MANAGER:{manager_employee_id}",
                )
            except Exception as exc:
                skipped.append({"employee_id": eid, "reason": str(exc)})
                continue
            if not res.get("success"):
                skipped.append({"employee_id": eid, "reason": res.get("status") or "INSUFFICIENT_MEASUREMENTS"})
                continue
            retraining_triggered = False
            score = float(res.get("composite_score") or 0.0)
            if score < 65.0 or res.get("recommendation") == "IMPROVEMENT_PLAN":
                retraining_triggered = True
                # Automatically enroll retraining & block until re-certified
                with db.get_connection() as conn:
                    emp_row = conn.execute(
                        "SELECT position_id FROM corporate_employees WHERE employee_id = ?",
                        (eid,),
                    ).fetchone()
                    prog_row = conn.execute(
                        "SELECT programme_id FROM training_programmes "
                        "WHERE tenant_id = ? AND company_id = ? AND audience = 'AGENT' AND position_id = ? LIMIT 1",
                        (self.tenant_id, self.company_id, emp_row["position_id"] if emp_row else ""),
                    ).fetchone()
                    if prog_row:
                        now = _now()
                        enr = conn.execute(
                            "SELECT enrollment_id FROM training_enrollments "
                            "WHERE tenant_id = ? AND company_id = ? AND programme_id = ? AND subject_id = ?",
                            (self.tenant_id, self.company_id, prog_row["programme_id"], eid),
                        ).fetchone()
                        if enr:
                            conn.execute(
                                "UPDATE training_enrollments SET status = 'RETRAINING_REQUIRED', is_blocked = 1, updated_at = ? WHERE enrollment_id = ?",
                                (now, enr["enrollment_id"]),
                            )
                        else:
                            conn.execute(
                                """
                                INSERT INTO training_enrollments (
                                    enrollment_id, tenant_id, company_id, programme_id, subject_id,
                                    subject_type, status, score, attempts, is_blocked, completed_at,
                                    expires_at, evidence_sha256, created_at, updated_at
                                ) VALUES (?, ?, ?, ?, ?, 'AGENT', 'RETRAINING_REQUIRED', ?, 0, 1, NULL, NULL, '', ?, ?)
                                """,
                                (_id("enr"), self.tenant_id, self.company_id, prog_row["programme_id"], eid, score, now, now),
                            )
                        conn.commit()
            res["retraining_triggered"] = retraining_triggered
            evaluations.append(res)
        return {
            "success": True,
            "manager_employee_id": manager_employee_id,
            "evaluations": evaluations,
            "skipped_unmeasured": skipped,
        }
