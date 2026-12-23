-- Prompt 05: AI CEO Organisation Builder, Regulatory Checklists, Corporate Workflows,
-- O6 Capability Gaps, Training & Recertification, Cadence, and Continuous Evolution
-- (PostgreSQL 16 + Forced RLS on all new tables).

-- Additive columns on kpi_definitions and corporate_positions (idempotent)
ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS formula TEXT NOT NULL DEFAULT '';
ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS owner_employee_id TEXT NOT NULL DEFAULT '';
ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS is_tailored INTEGER NOT NULL DEFAULT 1;
ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS last_measured_value DOUBLE PRECISION;
ALTER TABLE kpi_definitions ADD COLUMN IF NOT EXISTS last_measured_at DOUBLE PRECISION;

ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS human_required INTEGER NOT NULL DEFAULT 0;
ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS spending_limit_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0;
ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS escalation_path TEXT NOT NULL DEFAULT '';
ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS allowed_tools_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS training_programme_id TEXT NOT NULL DEFAULT '';
ALTER TABLE corporate_positions ADD COLUMN IF NOT EXISTS review_schedule TEXT NOT NULL DEFAULT 'MONTHLY';

CREATE TABLE IF NOT EXISTS company_org_blueprints (
    blueprint_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    build_mode TEXT NOT NULL DEFAULT 'TEMPLATE_ONLY',
    claimed_ai_designed INTEGER NOT NULL DEFAULT 0,
    disclosure TEXT NOT NULL DEFAULT '',
    archetype_id TEXT NOT NULL,
    adapted_from_archetype TEXT NOT NULL DEFAULT '',
    adaptations_json TEXT NOT NULL DEFAULT '[]',
    study_json TEXT NOT NULL DEFAULT '{}',
    classification_json TEXT NOT NULL DEFAULT '{}',
    strategy_json TEXT NOT NULL DEFAULT '{}',
    tool_matrix_json TEXT NOT NULL DEFAULT '[]',
    cadence_config_json TEXT NOT NULL DEFAULT '{}',
    owner_review_pack_json TEXT NOT NULL DEFAULT '{}',
    evolution_state_json TEXT NOT NULL DEFAULT '{}',
    style_profile_json TEXT NOT NULL DEFAULT '{}',
    records_refs_json TEXT NOT NULL DEFAULT '{}',
    proposed_departments_json TEXT NOT NULL DEFAULT '[]',
    build_status TEXT NOT NULL DEFAULT 'NO_MODEL',
    tailored INTEGER NOT NULL DEFAULT 0,
    tailor_queue_id TEXT NOT NULL DEFAULT '',
    tailor_error TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    model_used TEXT NOT NULL DEFAULT '',
    data_class TEXT NOT NULL DEFAULT 'TEST',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE(tenant_id, company_id)
);
CREATE INDEX IF NOT EXISTS idx_org_blueprints_tenant_company
    ON company_org_blueprints(tenant_id, company_id);
ALTER TABLE company_org_blueprints ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_org_blueprints FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_org_blueprints' AND policyname = 'tenant_isolation_company_org_blueprints') THEN
        CREATE POLICY tenant_isolation_company_org_blueprints ON company_org_blueprints
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_regulatory_items (
    item_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    blueprint_id TEXT NOT NULL,
    jurisdiction TEXT NOT NULL,
    authority TEXT NOT NULL,
    title TEXT NOT NULL,
    requirement_summary TEXT NOT NULL DEFAULT '',
    action_type TEXT NOT NULL DEFAULT 'INFORM_ONLY',
    source_url TEXT,
    checked_on TEXT,
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED_SOURCE',
    last_fetch_status INTEGER,
    last_fetched_at DOUBLE PRECISION,
    source_note TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_reg_items_tenant_company
    ON company_regulatory_items(tenant_id, company_id, jurisdiction);
ALTER TABLE company_regulatory_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_regulatory_items FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_regulatory_items' AND policyname = 'tenant_isolation_company_regulatory_items') THEN
        CREATE POLICY tenant_isolation_company_regulatory_items ON company_regulatory_items
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS corporate_workflow_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    workflow_code TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'CORPORATE',
    owner_employee_id TEXT DEFAULT '',
    owner_position_id TEXT DEFAULT '',
    auditor_employee_id TEXT DEFAULT '',
    audited_owner_employee_id TEXT DEFAULT '',
    current_step_index INTEGER NOT NULL DEFAULT 0,
    steps_json TEXT NOT NULL DEFAULT '[]',
    approvals_required_json TEXT NOT NULL DEFAULT '[]',
    sla_hours DOUBLE PRECISION NOT NULL DEFAULT 72.0,
    status TEXT NOT NULL DEFAULT 'READY',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    last_event_at DOUBLE PRECISION NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corp_wf_tenant_company
    ON corporate_workflow_runs(tenant_id, company_id, workflow_code, status);
ALTER TABLE corporate_workflow_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE corporate_workflow_runs FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'corporate_workflow_runs' AND policyname = 'tenant_isolation_corporate_workflow_runs') THEN
        CREATE POLICY tenant_isolation_corporate_workflow_runs ON corporate_workflow_runs
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS org_capability_gaps (
    gap_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    reporter_employee_id TEXT NOT NULL,
    requested_capability TEXT NOT NULL,
    task_context TEXT NOT NULL DEFAULT '',
    search_steps_json TEXT NOT NULL DEFAULT '[]',
    candidate_source TEXT NOT NULL DEFAULT '',
    license_spdx TEXT NOT NULL DEFAULT '',
    license_approved INTEGER NOT NULL DEFAULT 0,
    security_scan_status TEXT NOT NULL DEFAULT 'PENDING',
    sandbox_test_status TEXT NOT NULL DEFAULT 'PENDING',
    approval_id TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'OPEN',
    registered_version TEXT DEFAULT '',
    reason TEXT DEFAULT '',
    evidence_sha256 TEXT DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_cap_gaps_tenant_company
    ON org_capability_gaps(tenant_id, company_id, status);
ALTER TABLE org_capability_gaps ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_capability_gaps FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'org_capability_gaps' AND policyname = 'tenant_isolation_org_capability_gaps') THEN
        CREATE POLICY tenant_isolation_org_capability_gaps ON org_capability_gaps
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS training_programmes (
    programme_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    audience TEXT NOT NULL DEFAULT 'AGENT',
    position_id TEXT DEFAULT '',
    sop_id TEXT DEFAULT '',
    title TEXT NOT NULL,
    skill_pack_json TEXT NOT NULL DEFAULT '[]',
    practice_tasks_json TEXT NOT NULL DEFAULT '[]',
    lessons_json TEXT NOT NULL DEFAULT '[]',
    quiz_json TEXT NOT NULL DEFAULT '[]',
    pass_mark DOUBLE PRECISION NOT NULL DEFAULT 80.0,
    recert_interval_days INTEGER NOT NULL DEFAULT 90,
    version INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_training_prog_tenant_company
    ON training_programmes(tenant_id, company_id, audience);
ALTER TABLE training_programmes ENABLE ROW LEVEL SECURITY;
ALTER TABLE training_programmes FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'training_programmes' AND policyname = 'tenant_isolation_training_programmes') THEN
        CREATE POLICY tenant_isolation_training_programmes ON training_programmes
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS training_enrollments (
    enrollment_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    programme_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    subject_type TEXT NOT NULL DEFAULT 'AGENT',
    status TEXT NOT NULL DEFAULT 'ASSIGNED',
    score DOUBLE PRECISION,
    attempts INTEGER NOT NULL DEFAULT 0,
    is_blocked INTEGER NOT NULL DEFAULT 0,
    completed_at DOUBLE PRECISION,
    expires_at DOUBLE PRECISION,
    evidence_sha256 TEXT DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE(tenant_id, company_id, programme_id, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_training_enr_subject
    ON training_enrollments(tenant_id, company_id, subject_id, is_blocked);
ALTER TABLE training_enrollments ENABLE ROW LEVEL SECURITY;
ALTER TABLE training_enrollments FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'training_enrollments' AND policyname = 'tenant_isolation_training_enrollments') THEN
        CREATE POLICY tenant_isolation_training_enrollments ON training_enrollments
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS org_cadence_runs (
    cadence_run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    cadence_type TEXT NOT NULL,
    period_label TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    record_document_id TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'COMPLETED',
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_cadence_tenant_company
    ON org_cadence_runs(tenant_id, company_id, cadence_type);
ALTER TABLE org_cadence_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_cadence_runs FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'org_cadence_runs' AND policyname = 'tenant_isolation_org_cadence_runs') THEN
        CREATE POLICY tenant_isolation_org_cadence_runs ON org_cadence_runs
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS org_evolution_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    blueprint_version INTEGER NOT NULL,
    trigger_type TEXT NOT NULL,
    changes_json TEXT NOT NULL DEFAULT '{}',
    actor_id TEXT DEFAULT 'system',
    requires_owner_approval INTEGER NOT NULL DEFAULT 1,
    approval_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    evidence_sha256 TEXT DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_evolution_tenant_company
    ON org_evolution_events(tenant_id, company_id, blueprint_version);
ALTER TABLE org_evolution_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_evolution_events FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'org_evolution_events' AND policyname = 'tenant_isolation_org_evolution_events') THEN
        CREATE POLICY tenant_isolation_org_evolution_events ON org_evolution_events
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
