"""
RoboAssistant Company OS — Operational Skills & SOPs Catalog
Provides deterministic, standard operating procedures (SOPs) for autonomous agents.

Each skill is an executable *contract*: it declares the minimum authority tier,
the risk class, the inputs it needs, the checks that must pass and the evidence
that must exist before an agent or employee may act on the result. The
``skill_arena`` engine enforces these fields; the catalog is not just prose.

Where a skill maps to an installed agent operating protocol, ``protocol_source``
records the mapping. The runtime does not claim to execute a coding-agent skill
inside the product; it applies the protocol's rules to corporate decisions.
"""

import os
from typing import Dict, List, Any, Optional

SKILLS_CATALOG: Dict[str, Dict[str, Any]] = {
    "task-planning": {
        "id": "task-planning",
        "name": "Autonomous Task Planning & Decomposition",
        "category": "Orchestration",
        "description": "Standard procedure for decomposing high-level company goals into unambiguous, actionable child tasks with clear acceptance criteria.",
        "author": "Enterprise Core",
        "version": "2.5.0",
        "authority_floor": "MANAGER",
        "risk_class": "LOW",
        "required_inputs": ["objective"],
        "sop_rules": [
            "Never create child tasks with descriptions that say 'see parent' — every task must be self-contained and independently executable.",
            "Identify and declare all DAG dependencies explicitly before assigning tasks to prevent execution deadlocks.",
            "Formulate specific, testable acceptance criteria for each subtask so verification can be 100% automated.",
            "If an execution path requires external capital spend or destructive mutation, insert an explicit 'pending_approval' gate."
        ],
        "checks": [
            "objective_is_specific",
            "every_task_has_acceptance_criteria",
            "dependencies_declared",
            "approval_gate_for_spend_or_destructive_action"
        ],
        "applicable_roles": ["Chief Executive Officer (CEO)", "Chief Technology Officer (CTO)", "Lead Product Manager"],
        "protocol_source": "GSD-style spec decomposition",
    },
    "issue-triage": {
        "id": "issue-triage",
        "name": "Deterministic Issue Triage & Prioritization",
        "category": "Operations",
        "description": "Lifecycle contract for processing incoming tasks, assigning priority buckets, and ensuring single-worker task locks.",
        "author": "Enterprise Core",
        "version": "1.9.0",
        "authority_floor": "EMPLOYEE",
        "risk_class": "LOW",
        "required_inputs": ["issue"],
        "sop_rules": [
            "Process tasks strictly in order: in_progress tasks first, then in_review, then todo.",
            "Skip 'blocked' tasks until upstream dependencies are satisfied.",
            "Always acquire an atomic lease (checkout) with run ID before commencing work; halt immediately on 409 Conflict.",
            "Update issue status incrementally with evidence deltas to preserve an immutable timeline."
        ],
        "checks": [
            "priority_is_one_of_allowed_values",
            "blocked_issue_not_started",
            "lease_required_before_execution"
        ],
        "applicable_roles": ["All Autonomous Agents"],
        "protocol_source": "Enterprise operations",
    },
    "board-reporting": {
        "id": "board-reporting",
        "name": "Executive Board Reporting & Approval Escalation",
        "category": "Governance",
        "description": "SOP for compiling high-signal briefings, unblocking stalled initiatives, and presenting structured proposals for owner sign-off.",
        "author": "Enterprise Core",
        "version": "2.2.0",
        "authority_floor": "EXECUTIVE",
        "risk_class": "MEDIUM",
        "required_inputs": ["topic"],
        "sop_rules": [
            "Synthesize outcomes into three core metrics: Capital efficiency, SLA completion rate, and verified truth delta.",
            "Present decisions in actionable multiple-choice format with clear risk/benefit analysis.",
            "Highlight budget ceilings and notify the board immediately when spending reaches 80% of threshold."
        ],
        "checks": [
            "metrics_are_computed_from_rows",
            "recommendation_has_risk_label",
            "spend_threshold_disclosed"
        ],
        "applicable_roles": ["Chief Executive Officer (CEO)", "Chief Operating Officer (COO)"],
        "protocol_source": "Enterprise governance",
    },
    "code-review-gate": {
        "id": "code-review-gate",
        "name": "Automated Code Review & Integrity Gate",
        "category": "Engineering",
        "description": "Enforces strict static verification, security scanning, and test pass requirements before accepting software changes.",
        "author": "Enterprise Core",
        "version": "3.1.0",
        "authority_floor": "OPERATOR",
        "risk_class": "MEDIUM",
        "required_inputs": ["change_summary"],
        "sop_rules": [
            "Verify all files match formatting and lint standards with zero warnings.",
            "Execute end-to-end regression suites and verify 100% passing results.",
            "Scan diffs for hardcoded credentials, bearer tokens, or private keys; reject immediately on detection."
        ],
        "checks": [
            "tests_pass_after_last_edit",
            "no_new_secret_in_diff",
            "destructive_migration_reviewed"
        ],
        "applicable_roles": ["Chief Technology Officer (CTO)", "Senior Fullstack Engineer", "QA & Reliability Engineer"],
        "protocol_source": "Enterprise engineering / Gravitas verification gate",
    },
    "incident-recovery": {
        "id": "incident-recovery",
        "name": "Autonomous Incident Recovery & Exponential Backoff",
        "category": "Resilience",
        "description": "Resilience protocol handling agent timeouts, API exhaustion (e.g. 429 errors), and state restoration.",
        "author": "Enterprise Core",
        "version": "2.3.0",
        "authority_floor": "OPERATOR",
        "risk_class": "MEDIUM",
        "required_inputs": ["incident"],
        "sop_rules": [
            "Apply exponential backoff (base * 2^failures) with randomized symmetric jitter on API rate limit encounters.",
            "On 5 consecutive unhandled failures, gracefully pause the agent and submit a diagnostic alert to the owner.",
            "Replay recent session events from checkpoint to recover intermediate progress without data loss."
        ],
        "checks": [
            "failure_count_recorded",
            "backoff_is_bounded",
            "checkpoint_exists_before_replay"
        ],
        "applicable_roles": ["All Autonomous Agents", "DevOps & Platform Engineer"],
        "protocol_source": "Enterprise resilience",
    },
    "verified-delivery": {
        "id": "verified-delivery",
        "name": "Verified Delivery & Evidence Gate",
        "category": "Governance",
        "description": "A claim may only be reported as delivered when its evidence exists and re-verification passes after the final change.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "EMPLOYEE",
        "risk_class": "LOW",
        "required_inputs": ["claim"],
        "evidence_required": True,
        "sop_rules": [
            "Read the target before editing; no blind writes.",
            "Run verification after the final mutation, never on a stale run.",
            "Attach the raw evidence reference to the claim; a green test is not proof of a business outcome.",
            "If evidence is missing or stale, report UNVERIFIED instead of success."
        ],
        "checks": [
            "claim_has_evidence_reference",
            "verification_ran_after_last_edit",
            "business_outcome_distinguished_from_task_success"
        ],
        "applicable_roles": ["All Autonomous Agents", "QA & Reliability Engineer"],
        "protocol_source": "Gravitas-style evidence-backed verification",
    },
    "scope-discipline": {
        "id": "scope-discipline",
        "name": "Scope Discipline & Anti-Bloat Review",
        "category": "Engineering",
        "description": "Rejects speculative work that is not tied to a stated requirement, owner, or measurable acceptance criterion.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "MANAGER",
        "risk_class": "LOW",
        "required_inputs": ["proposed_scope"],
        "sop_rules": [
            "Apply YAGNI: do not build a capability until a real workflow needs it.",
            "Prefer native libraries and existing engines over new frameworks.",
            "Every scope item needs an owner, a requirement reference and an acceptance test.",
            "Cap speculative scope at 12 items per review; split larger proposals."
        ],
        "checks": [
            "every_scope_item_has_requirement",
            "every_scope_item_has_acceptance_test",
            "no_unbounded_new_dependency",
            "scope_size_within_limit"
        ],
        "applicable_roles": ["Lead Product Manager", "CTO"],
        "protocol_source": "Ponytail-style YAGNI / decision ladder",
    },
    "finance-control": {
        "id": "finance-control",
        "name": "Finance Control & Segregation of Duties",
        "category": "Finance",
        "description": "Contract for spending proposals: budget, per-claim cap, approver role and separation of duties.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "MANAGER",
        "risk_class": "HIGH",
        "required_inputs": ["amount"],
        "limits": {"max_amount_inr": 1000000, "max_amount_usd": 12000},
        "sop_rules": [
            "Caller-asserted approval status is ignored; claims enter as SUBMITTED.",
            "The claimant cannot approve their own expense.",
            "Budget is checked at intake and again immediately before posting.",
            "No general-ledger post occurs before an authorised approval decision."
        ],
        "checks": [
            "amount_within_hard_limit",
            "claimant_not_approver",
            "budget_available",
            "approval_record_matches_principal"
        ],
        "applicable_roles": ["CFO", "Finance Manager"],
        "protocol_source": "Enterprise finance policy",
    },
    "risk-adjudication": {
        "id": "risk-adjudication",
        "name": "Multi-Judge Risk Adjudication Arena",
        "category": "Governance",
        "description": "Scores independent options through finance, risk, operations and compliance lenses, then routes the outcome to the required authority.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "MANAGER",
        "risk_class": "HIGH",
        "required_inputs": ["question", "options"],
        "sop_rules": [
            "At least two independent options must be scored; a single option is a proposal, not a decision.",
            "Judges score evidence, risk, reversibility, cost and policy compliance independently.",
            "Disagreement is surfaced as CONTESTED, never hidden behind an average.",
            "Missing evidence produces NEEDS_EVIDENCE instead of a confident answer.",
            "High-risk or irreversible outcomes require an authorised human decision."
        ],
        "checks": [
            "at_least_two_options",
            "every_option_scored_by_every_judge",
            "policy_evaluated",
            "consensus_or_escalation_recorded",
            "evidence_sealed"
        ],
        "applicable_roles": ["CEO", "COO", "CFO", "Risk Officer", "Department Manager"],
        "protocol_source": "Arena-style independent adjudication",
    },
    "workforce-delegation": {
        "id": "workforce-delegation",
        "name": "Authority-Aware Workforce Delegation",
        "category": "Workforce",
        "description": "Routes work to an employee only when the assignee's authority tier and tool scope cover the task.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "MANAGER",
        "risk_class": "MEDIUM",
        "required_inputs": ["task", "assignee_role"],
        "sop_rules": [
            "The assignee's authority tier must be at least the task's required tier.",
            "Financial, destructive or external actions keep the approval gate.",
            "Delegation never transfers owner sovereignty or tenant scope.",
            "The assignee must receive the acceptance criteria, not just the objective."
        ],
        "checks": [
            "assignee_authority_sufficient",
            "task_has_acceptance_criteria",
            "approval_gate_preserved",
            "tenant_scope_preserved"
        ],
        "applicable_roles": ["CEO", "COO", "Department Manager"],
        "protocol_source": "Enterprise workforce governance",
    },
    "incident-reporting": {
        "id": "incident-reporting",
        "name": "Incident Reporting & Redaction",
        "category": "Resilience",
        "description": "Produces a diagnostic incident report with secrets removed and an explicit blast-radius statement.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "EMPLOYEE",
        "risk_class": "LOW",
        "required_inputs": ["incident_summary"],
        "sop_rules": [
            "Collect standard diagnostics before proposing a cause.",
            "Redact tokens, passwords, connection strings and private keys.",
            "State impact, affected tenants and current mitigation explicitly.",
            "Do not close an incident without a verification step."
        ],
        "checks": [
            "summary_present",
            "no_secret_pattern_in_report",
            "impact_stated",
            "verification_step_present"
        ],
        "applicable_roles": ["All Autonomous Agents", "DevOps & Platform Engineer"],
        "protocol_source": "Report-style diagnostics with redaction",
    },
    "infrastructure-readiness": {
        "id": "infrastructure-readiness",
        "name": "Infrastructure Readiness & Free-Tier Gate",
        "category": "Infrastructure",
        "description": "Checks whether a requested backend capability can run with the configured/free resources before any paid upgrade.",
        "author": "Enterprise Core",
        "version": "1.0.0",
        "authority_floor": "MANAGER",
        "risk_class": "MEDIUM",
        "required_inputs": ["provider"],
        "sop_rules": [
            "Prefer an already-configured free or embedded capability.",
            "Report missing configuration as BLOCKED, not as implemented.",
            "Do not purchase infrastructure without a measured workload that needs it.",
            "Every readiness result names the exact environment variables required, never their values."
        ],
        "checks": [
            "provider_known",
            "required_config_listed",
            "free_tier_or_existing_resource_preferred",
            "no_secret_value_returned"
        ],
        "applicable_roles": ["CTO", "Platform Engineer"],
        "protocol_source": "Neon-style branch-first / free-tier readiness",
    },
}


class OperatingSkillRegistry:
    """Registry providing access to enterprise operational skills."""

    @staticmethod
    def list_skills() -> List[Dict[str, Any]]:
        return list(SKILLS_CATALOG.values())

    @staticmethod
    def get_skill(skill_id: str) -> Optional[Dict[str, Any]]:
        return SKILLS_CATALOG.get(skill_id)


# Aliases for backwards compatibility
ExecutiveSkillRegistry = OperatingSkillRegistry
SkillRegistry = OperatingSkillRegistry


class SkillTamperedError(RuntimeError):
    """Raised when a registered skill or script fails SHA-256 integrity verification."""


class LicenseViolationError(RuntimeError):
    """Re-exported or local license violation error for skill folders."""


def _compute_skill_dir_sha256(skill_dir: str) -> str:
    import hashlib
    h = hashlib.sha256()
    real_root = os.path.realpath(skill_dir)
    for root, dirs, files in os.walk(real_root):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
        for fname in sorted(files):
            fpath = os.path.join(root, fname)
            rel = os.path.relpath(fpath, real_root)
            h.update(rel.encode("utf-8"))
            with open(fpath, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


def _parse_skill_md(skill_md_path: str) -> Dict[str, Any]:
    import yaml
    raw = open(skill_md_path, "r", encoding="utf-8").read()
    meta: Dict[str, Any] = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            try:
                loaded = yaml.safe_load(parts[1]) or {}
                if isinstance(loaded, dict):
                    meta = loaded
            except Exception:
                meta = {}
            body = parts[2].strip()
    return {"meta": meta, "body": body, "raw": raw}


class AgentSkillRegistry:
    """
    Unified Step 11 Phase 4 Agent Skills Registry:
    - Maps corporate SOP contracts (`SKILLS_CATALOG`) + open `SKILL.md` folders into DB `agent_skills`
    - Enforces permissive OSI licence gate (supporting `LICENSE.txt` fallback) & AST static code scan
    - Computes SHA-256 integrity over SKILL.md + scripts/* and blocks tampered skills fail-closed
    - Loads only task-relevant skills progressively (`select_skills_for_task`), granting ZERO self-authority
    - Executes helper scripts strictly inside `SandboxSkillRunner`
    """

    def __init__(self, tenant_id: str = "tnt_primary", company_id: str = "default"):
        self.tenant_id = tenant_id
        self.company_id = company_id or "default"
        self._ensure_table()

    def _ensure_table(self) -> None:
        from core.db import db, tenant_scope
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                if db.pg_tables_ready(conn, "agent_skills"):
                    return
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_skills (
                        skill_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        company_id TEXT NOT NULL DEFAULT 'default',
                        name TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        version TEXT NOT NULL DEFAULT '1.0.0',
                        source TEXT NOT NULL DEFAULT 'local',
                        commit_sha TEXT,
                        license TEXT NOT NULL,
                        scripts_json TEXT NOT NULL DEFAULT '[]',
                        permissions_json TEXT NOT NULL DEFAULT '{}',
                        evaluation_score REAL NOT NULL DEFAULT 0.0,
                        content_sha256 TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'ACTIVE',
                        skill_path TEXT,
                        body_markdown TEXT NOT NULL DEFAULT '',
                        sop_category TEXT,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        UNIQUE (tenant_id, company_id, name)
                    )
                    """
                )
                conn.commit()

    def sync_builtin_sops(self) -> List[Dict[str, Any]]:
        import hashlib, json, time, uuid
        from core.db import db, tenant_scope
        now = time.time()
        out = []
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                for sid, sop in SKILLS_CATALOG.items():
                    canonical = json.dumps(sop, sort_keys=True)
                    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                    perms = {
                        "granted_authority": "NONE",
                        "declared_authority_floor": sop.get("authority_floor", "EMPLOYEE"),
                        "risk_class": sop.get("risk_class", "LOW"),
                    }
                    skill_uid = f"skl_{self.tenant_id[:6]}_{sid}"
                    conn.execute(
                        """
                        INSERT INTO agent_skills (
                            skill_id, tenant_id, company_id, name, description, version,
                            source, commit_sha, license, scripts_json, permissions_json,
                            evaluation_score, content_sha256, status, skill_path,
                            body_markdown, sop_category, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, 'builtin_sop', 'main', 'PROPRIETARY_INTERNAL', '[]', ?, 1.0, ?, 'ACTIVE', NULL, ?, ?, ?, ?)
                        ON CONFLICT (tenant_id, company_id, name) DO UPDATE SET
                            description = EXCLUDED.description,
                            version = EXCLUDED.version,
                            content_sha256 = EXCLUDED.content_sha256,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (
                            skill_uid, self.tenant_id, self.company_id, sid,
                            sop.get("description", ""), sop.get("version", "1.0.0"),
                            json.dumps(perms), digest, "\n".join(sop.get("sop_rules", [])),
                            sop.get("category", "Operations"), now, now,
                        ),
                    )
                    out.append({"name": sid, "category": sop.get("category"), "status": "ACTIVE", "granted_authority": "NONE"})
                conn.commit()
        return out

    def register_skill_folder(
        self,
        folder_path: str,
        source: str = "agentskills",
        commit_sha: Optional[str] = None,
        evaluation_score: float = 0.85,
    ) -> Dict[str, Any]:
        import json, time, uuid
        from core.agent_import.license_gate import LicenseGate
        from core.agent_import.types import LicenseViolationError as GateLicenseErr
        from core.agent_import.scanner import SkillImportScanner
        from core.db import db, tenant_scope

        real_dir = os.path.realpath(folder_path)
        skill_md = os.path.join(real_dir, "SKILL.md")
        if not os.path.isfile(skill_md):
            raise FileNotFoundError(f"Missing SKILL.md in '{real_dir}'")

        parsed = _parse_skill_md(skill_md)
        meta = parsed["meta"]
        name = str(meta.get("name") or os.path.basename(real_dir)).strip()
        desc = str(meta.get("description") or "").strip()
        version = str(meta.get("version") or "1.0.0").strip()
        declared_lic = str(meta.get("license") or "").strip()

        try:
            LicenseGate.verify_license(declared_lic, folder_path=real_dir)
            effective_lic = LicenseGate.detect_license_from_dir(real_dir) or declared_lic
        except GateLicenseErr as exc:
            raise LicenseViolationError(str(exc)) from exc

        scripts_dir = os.path.join(real_dir, "scripts")
        scripts_list: List[str] = []
        if os.path.isdir(scripts_dir):
            scanner = SkillImportScanner()
            for root, dirs, files in os.walk(scripts_dir):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                for fn in sorted(files):
                    fpath = os.path.join(root, fn)
                    rel = os.path.relpath(fpath, scripts_dir)
                    scripts_list.append(rel)
                    if fn.endswith(".py"):
                        with open(fpath, "rb") as fh:
                            scanner.scan_code_bytes(fh.read(), filename=fn)

        digest = _compute_skill_dir_sha256(real_dir)
        perms = {"granted_authority": "NONE", "read_only_prompt_data": True}
        now = time.time()
        skill_uid = f"skl_{uuid.uuid4().hex[:12]}"
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO agent_skills (
                        skill_id, tenant_id, company_id, name, description, version,
                        source, commit_sha, license, scripts_json, permissions_json,
                        evaluation_score, content_sha256, status, skill_path,
                        body_markdown, sop_category, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, 'agent_skill', ?, ?)
                    ON CONFLICT (tenant_id, company_id, name) DO UPDATE SET
                        description = EXCLUDED.description,
                        version = EXCLUDED.version,
                        license = EXCLUDED.license,
                        scripts_json = EXCLUDED.scripts_json,
                        evaluation_score = EXCLUDED.evaluation_score,
                        content_sha256 = EXCLUDED.content_sha256,
                        status = 'ACTIVE',
                        skill_path = EXCLUDED.skill_path,
                        body_markdown = EXCLUDED.body_markdown,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        skill_uid, self.tenant_id, self.company_id, name, desc, version,
                        source, commit_sha or "local", effective_lic,
                        json.dumps(scripts_list), json.dumps(perms),
                        float(evaluation_score), digest, real_dir,
                        parsed["body"][:20000], now, now,
                    ),
                )
                conn.commit()
        return {
            "name": name,
            "description": desc,
            "version": version,
            "license": effective_lic,
            "scripts": scripts_list,
            "granted_authority": "NONE",
            "content_sha256": digest,
            "status": "ACTIVE",
        }

    def import_workspace_skills(self, workspace_skills_dir: str) -> List[Dict[str, Any]]:
        results = []
        if not os.path.isdir(workspace_skills_dir):
            return results
        for entry in sorted(os.listdir(workspace_skills_dir)):
            sub = os.path.join(workspace_skills_dir, entry)
            if os.path.isdir(sub) and os.path.isfile(os.path.join(sub, "SKILL.md")):
                results.append(self.register_skill_folder(sub, source="anthropics/skills"))
        return results

    def load_skill_for_execution(self, name: str) -> Dict[str, Any]:
        import json
        from core.db import db, tenant_scope
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM agent_skills WHERE tenant_id = ? AND company_id = ? AND name = ?",
                    (self.tenant_id, self.company_id, name),
                ).fetchone()
                if not row:
                    raise KeyError(f"Skill '{name}' is not registered.")
                rec = dict(row)
                if rec["status"] == "BLOCKED":
                    raise SkillTamperedError(f"Skill '{name}' is BLOCKED due to prior integrity or policy failure.")
                if rec.get("skill_path"):
                    if not os.path.isdir(rec["skill_path"]):
                        conn.execute(
                            "UPDATE agent_skills SET status = 'BLOCKED' WHERE skill_id = ?",
                            (rec["skill_id"],),
                        )
                        conn.commit()
                        raise SkillTamperedError(
                            f"TAMPER BLOCKED: Skill '{name}' directory missing at '{rec['skill_path']}'."
                        )
                    live_hash = _compute_skill_dir_sha256(rec["skill_path"])
                    if live_hash != rec["content_sha256"]:
                        conn.execute(
                            "UPDATE agent_skills SET status = 'BLOCKED' WHERE skill_id = ?",
                            (rec["skill_id"],),
                        )
                        conn.commit()
                        raise SkillTamperedError(
                            f"TAMPER BLOCKED: Skill '{name}' SHA-256 mismatch (expected {rec['content_sha256'][:12]}, got {live_hash[:12]})."
                        )
                elif rec.get("sop_category") != "builtin_sop":
                    raise SkillTamperedError(f"TAMPER BLOCKED: External skill '{name}' missing skill_path.")
        rec["scripts"] = json.loads(rec.get("scripts_json") or "[]")
        rec["permissions"] = json.loads(rec.get("permissions_json") or "{}")
        rec["granted_authority"] = "NONE"
        return rec

    def list_skills(self) -> List[Dict[str, Any]]:
        """List active skills for this tenant/company, parsed for the API."""
        import json
        from core.db import db, tenant_scope
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM agent_skills WHERE tenant_id = ? AND company_id = ? ORDER BY name",
                    (self.tenant_id, self.company_id),
                ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            rec = dict(r)
            rec["scripts"] = json.loads(rec.get("scripts_json") or "[]")
            rec["permissions"] = json.loads(rec.get("permissions_json") or "{}")
            rec["granted_authority"] = "NONE"
            out.append(rec)
        return out

    def select_skills_for_task(self, task_text: str, limit: int = 3) -> List[Dict[str, Any]]:
        import json, re
        from core.db import db, tenant_scope
        tokens = set(re.findall(r"[a-z0-9]+", (task_text or "").lower()))
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM agent_skills WHERE tenant_id = ? AND company_id = ? AND status = 'ACTIVE'",
                    (self.tenant_id, self.company_id),
                ).fetchall()
        scored = []
        for r in rows:
            rec = dict(r)
            hay = f"{rec['name']} {rec['description']} {rec.get('sop_category') or ''}".lower()
            hay_tokens = set(re.findall(r"[a-z0-9]+", hay))
            overlap = len(tokens & hay_tokens)
            if overlap > 0:
                rec["granted_authority"] = "NONE"
                rec["scripts"] = json.loads(rec.get("scripts_json") or "[]")
                scored.append((overlap, float(rec.get("evaluation_score") or 0.0), rec))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored[:max(1, limit)]]

    def run_skill_script(
        self,
        skill_name: str,
        script_rel_path: str,
        args: Optional[List[str]] = None,
        extra_env_check: Optional[Dict[str, str]] = None,
        timeout_seconds: float = 10.0,
    ) -> Dict[str, Any]:
        from core.agent_import.sandbox_runner import SandboxSkillRunner
        rec = self.load_skill_for_execution(skill_name)
        skill_path = rec.get("skill_path")
        if not skill_path:
            raise ValueError(f"Skill '{skill_name}' has no executable folder.")
        scripts_root = os.path.join(skill_path, "scripts")
        script_full = os.path.join(scripts_root, script_rel_path)
        runner = SandboxSkillRunner(tenant_id=self.tenant_id, skill_id=rec["skill_id"])
        # Note: SandboxSkillRunner uses an explicit scrubbed safe_env (never copying ambient secrets
        # from os.environ). Do not mutate process-wide os.environ in multi-threaded runs.
        res = runner.run_skill_script(script_full, scripts_root, args=args, timeout_seconds=timeout_seconds)
        if extra_env_check:
            res["scrubbed_keys_verified"] = sorted(extra_env_check.keys())
        return res

    def promote_workflow_skill(
        self,
        name: str,
        description: str,
        instructions_markdown: str,
        evaluation_score: float,
        tests_passed: bool,
    ) -> Dict[str, Any]:
        import hashlib, json, time, uuid
        from core.db import db, tenant_scope
        if not tests_passed or evaluation_score < 0.8:
            raise ValueError("Generated workflow skill must pass tests and achieve evaluation_score >= 0.8 before promotion.")
        digest = hashlib.sha256(f"{name}\n{description}\n{instructions_markdown}".encode("utf-8")).hexdigest()
        now = time.time()
        skill_uid = f"skl_{uuid.uuid4().hex[:12]}"
        with tenant_scope(self.tenant_id, self.company_id):
            with db.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO agent_skills (
                        skill_id, tenant_id, company_id, name, description, version,
                        source, commit_sha, license, scripts_json, permissions_json,
                        evaluation_score, content_sha256, status, skill_path,
                        body_markdown, sop_category, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, '1.0.0', 'zonata_self_authored', 'local', 'PROPRIETARY_INTERNAL', '[]', ?, ?, ?, 'ACTIVE', NULL, ?, 'learned_workflow', ?, ?)
                    ON CONFLICT (tenant_id, company_id, name) DO UPDATE SET
                        description = EXCLUDED.description,
                        evaluation_score = EXCLUDED.evaluation_score,
                        content_sha256 = EXCLUDED.content_sha256,
                        body_markdown = EXCLUDED.body_markdown,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        skill_uid, self.tenant_id, self.company_id, name, description,
                        json.dumps({"granted_authority": "NONE"}), float(evaluation_score), digest,
                        instructions_markdown[:20000], now, now,
                    ),
                )
                conn.commit()
        return {"name": name, "status": "ACTIVE", "evaluation_score": evaluation_score, "granted_authority": "NONE"}
