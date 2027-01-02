-- PR 1 (fix/docker-render-readyz-smoke): Additive migration ensuring all 31 runtime tables
-- referenced by core/db.py exist in PostgreSQL 16 for standalone release-step deploys
-- (python3 -m migrations.pg_runner + ZONATA_SKIP_STARTUP_MIGRATIONS=1).

CREATE TABLE IF NOT EXISTS organizations (
    org_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    parent_org_id TEXT,
    legal_name TEXT NOT NULL,
    trade_name TEXT NOT NULL,
    jurisdiction TEXT NOT NULL DEFAULT 'US-DE',
    tax_identifier TEXT,
    incorporation_date DOUBLE PRECISION,
    fiscal_year_start_month INTEGER NOT NULL DEFAULT 1,
    base_currency TEXT NOT NULL DEFAULT 'USD',
    governance_model TEXT NOT NULL DEFAULT 'AUTONOMOUS_EXECUTIVE_HYBRID',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    metadata JSON,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_org_id) REFERENCES organizations(org_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS corporate_departments (
    department_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    parent_department_id TEXT,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    cost_center_code TEXT NOT NULL,
    head_position_id TEXT,
    operating_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    headcount_ceiling INTEGER NOT NULL DEFAULT 10,
    current_headcount INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_department_id) REFERENCES corporate_departments(department_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS corporate_positions (
    position_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    department_id TEXT NOT NULL,
    reports_to_position_id TEXT,
    position_code TEXT NOT NULL,
    title TEXT NOT NULL,
    hierarchy_level TEXT NOT NULL,
    job_family TEXT NOT NULL,
    headcount_limit INTEGER NOT NULL DEFAULT 1,
    current_filled_count INTEGER NOT NULL DEFAULT 0,
    default_authority_profile_id TEXT,
    is_executive INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (department_id) REFERENCES corporate_departments(department_id) ON DELETE CASCADE,
    FOREIGN KEY (reports_to_position_id) REFERENCES corporate_positions(position_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS corporate_employees (
    employee_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    position_id TEXT NOT NULL,
    department_id TEXT NOT NULL,
    identity_type TEXT NOT NULL DEFAULT 'AI_EMPLOYEE',
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    work_email TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL DEFAULT 'PROPOSED',
    authority_profile_id TEXT,
    knowledge_profile_id TEXT,
    performance_rating DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    total_tokens_used INTEGER NOT NULL DEFAULT 0,
    total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    allocated_monthly_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 500.0,
    spent_monthly_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    emergency_killswitch INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (position_id) REFERENCES corporate_positions(position_id) ON DELETE RESTRICT,
    FOREIGN KEY (department_id) REFERENCES corporate_departments(department_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS sop_definitions (
    sop_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    department_id TEXT NOT NULL,
    sop_code TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    cadence TEXT NOT NULL DEFAULT 'EVENT_DRIVEN',
    risk_level TEXT NOT NULL DEFAULT 'MEDIUM',
    objective TEXT NOT NULL,
    trigger_conditions JSON NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (department_id) REFERENCES corporate_departments(department_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sop_versions (
    version_id TEXT PRIMARY KEY,
    sop_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    version_semver TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    steps_definition JSON NOT NULL,
    input_schema JSON NOT NULL,
    output_schema JSON NOT NULL,
    anti_gaming_rules JSON NOT NULL,
    required_authority_level TEXT NOT NULL DEFAULT 'DELEGATED',
    evidence_requirements JSON NOT NULL,
    author_employee_id TEXT NOT NULL,
    approved_by_role TEXT,
    approved_at DOUBLE PRECISION,
    sha256_hash TEXT NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (sop_id) REFERENCES sop_definitions(sop_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employee_kras (
    kra_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    position_id TEXT NOT NULL,
    strategic_objective_id TEXT,
    name TEXT NOT NULL,
    weight_percentage DOUBLE PRECISION NOT NULL DEFAULT 25.0,
    accountability_statement TEXT NOT NULL,
    responsibility TEXT,
    associated_workflows JSON,
    associated_kpi_ids JSON,
    allowed_tools JSON,
    authority_scope JSON,
    escalation_rules JSON,
    expected_outcomes JSON,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
    -- No FKs here: KRA rows are shared by the canonical corporate_employees
    -- registry and the V7 ai_employees registry, which have independent
    -- tenant/employee lifecycles. Referential checks are enforced in code.
);

CREATE TABLE IF NOT EXISTS kpi_definitions (
    kpi_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    kra_id TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    definition TEXT NOT NULL,
    unit TEXT NOT NULL,
    polarity TEXT NOT NULL DEFAULT 'HIGHER_IS_BETTER',
    target_value DOUBLE PRECISION NOT NULL,
    threshold_warning DOUBLE PRECISION NOT NULL,
    threshold_critical DOUBLE PRECISION NOT NULL,
    paired_counter_metric_id TEXT,
    counter_metric_weight DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    data_source_feed TEXT NOT NULL,
    verification_method TEXT NOT NULL DEFAULT 'TRANSACTION_RECONCILIATION',
    measurement_frequency TEXT NOT NULL DEFAULT 'DAILY',
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (kra_id) REFERENCES employee_kras(kra_id) ON DELETE CASCADE,
    FOREIGN KEY (paired_counter_metric_id) REFERENCES kpi_definitions(kpi_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS agent_templates (
    template_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    slug TEXT NOT NULL,
    description TEXT NOT NULL,
    role_category TEXT NOT NULL,
    default_capabilities JSON NOT NULL,
    default_toolset JSON NOT NULL,
    sandbox_requirements JSON NOT NULL,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_template_versions (
    version_id TEXT PRIMARY KEY,
    template_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    semver TEXT NOT NULL,
    system_prompt_scaffold TEXT NOT NULL,
    capability_manifest JSON NOT NULL,
    tool_manifest JSON NOT NULL,
    resource_limits JSON NOT NULL,
    sbom_hash TEXT NOT NULL,
    signature TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (template_id) REFERENCES agent_templates(template_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_capabilities (
    capability_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    input_schema JSON NOT NULL,
    output_schema JSON NOT NULL,
    risk_class TEXT NOT NULL DEFAULT 'READ_ONLY',
    cost_per_call_usd DOUBLE PRECISION NOT NULL DEFAULT 0.001,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_instances (
    instance_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    template_version_id TEXT NOT NULL,
    bound_employee_id TEXT,
    host_runtime_id TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL DEFAULT 'IDLE',
    current_lease_id TEXT,
    allocated_tokens INTEGER NOT NULL DEFAULT 100000,
    used_tokens INTEGER NOT NULL DEFAULT 0,
    cost_incurred_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    last_heartbeat DOUBLE PRECISION NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (template_version_id) REFERENCES agent_template_versions(version_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS agent_leases (
    lease_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    leased_by_employee_id TEXT NOT NULL,
    mission_id TEXT,
    task_id TEXT,
    lease_state TEXT NOT NULL DEFAULT 'ACTIVE',
    acquired_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    released_at DOUBLE PRECISION,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (instance_id) REFERENCES agent_instances(instance_id) ON DELETE CASCADE,
    FOREIGN KEY (leased_by_employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_execution_sessions (
    session_id TEXT PRIMARY KEY,
    lease_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    session_token_hash TEXT NOT NULL,
    memory_scope_id TEXT NOT NULL,
    isolation_tier TEXT NOT NULL DEFAULT 'EPHEMERAL_CONTAINER',
    credential_handle_ids JSON NOT NULL,
    execution_status TEXT NOT NULL DEFAULT 'RUNNING',
    tokens_consumed INTEGER NOT NULL DEFAULT 0,
    cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    started_at DOUBLE PRECISION NOT NULL,
    ended_at DOUBLE PRECISION,
    FOREIGN KEY (lease_id) REFERENCES agent_leases(lease_id) ON DELETE CASCADE,
    FOREIGN KEY (instance_id) REFERENCES agent_instances(instance_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS corporate_knowledge_assets (
    asset_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    department_id TEXT,
    title TEXT NOT NULL,
    classification_level TEXT NOT NULL DEFAULT 'INTERNAL',
    dlp_inspection_status TEXT NOT NULL DEFAULT 'CLEAN',
    allowed_roles JSON NOT NULL,
    content_hash TEXT NOT NULL,
    storage_uri TEXT NOT NULL,
    is_customer_safe INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS corporate_missions (
    mission_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    title TEXT NOT NULL,
    objective_statement TEXT NOT NULL,
    lead_employee_id TEXT NOT NULL,
    sponsor_executive_role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLANNING',
    priority_level TEXT NOT NULL DEFAULT 'P1',
    budget_limit_usd DOUBLE PRECISION NOT NULL DEFAULT 1000.0,
    spent_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    progress_percentage DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    target_delivery_timestamp DOUBLE PRECISION NOT NULL,
    completed_at DOUBLE PRECISION,
    outcome_evidence_hash TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (lead_employee_id) REFERENCES corporate_employees(employee_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS cross_department_collaborations (
    collab_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    initiator_dept_id TEXT NOT NULL,
    target_dept_id TEXT NOT NULL,
    deliverable_description TEXT NOT NULL,
    sla_turnaround_hours DOUBLE PRECISION NOT NULL DEFAULT 24.0,
    shared_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    escalation_owner_role TEXT NOT NULL DEFAULT 'EXEC_COO',
    status TEXT NOT NULL DEFAULT 'REQUESTED',
    accepted_at DOUBLE PRECISION,
    fulfilled_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (mission_id) REFERENCES corporate_missions(mission_id) ON DELETE CASCADE,
    FOREIGN KEY (initiator_dept_id) REFERENCES corporate_departments(department_id) ON DELETE RESTRICT,
    FOREIGN KEY (target_dept_id) REFERENCES corporate_departments(department_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS employee_authority_profiles (
    profile_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    name TEXT NOT NULL,
    max_spend_single_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    max_spend_monthly_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    max_risk_level TEXT NOT NULL DEFAULT 'LOW',
    can_hire INTEGER NOT NULL DEFAULT 0,
    can_fire INTEGER NOT NULL DEFAULT 0,
    can_enter_contracts INTEGER NOT NULL DEFAULT 0,
    can_delegate INTEGER NOT NULL DEFAULT 0,
    can_modify_sops INTEGER NOT NULL DEFAULT 0,
    dual_approval_required INTEGER NOT NULL DEFAULT 0,
    allowed_data_classifications JSON NOT NULL,
    forbidden_tool_patterns JSON NOT NULL,
    approved_tools JSON NOT NULL,
    signature_hash TEXT NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employee_knowledge_profiles (
    profile_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    clearance_level TEXT NOT NULL DEFAULT 'INTERNAL',
    permitted_domains JSON NOT NULL,
    permitted_systems JSON NOT NULL,
    forbidden_topics JSON NOT NULL,
    max_retrieval_tokens INTEGER NOT NULL DEFAULT 8192,
    data_residency_jurisdictions JSON NOT NULL,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employee_performance_reviews (
    review_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    review_period_start DOUBLE PRECISION NOT NULL,
    review_period_end DOUBLE PRECISION NOT NULL,
    kpi_achievement_score DOUBLE PRECISION NOT NULL,
    sop_compliance_score DOUBLE PRECISION NOT NULL,
    anti_gaming_compliance_score DOUBLE PRECISION NOT NULL,
    collaboration_sla_score DOUBLE PRECISION NOT NULL,
    composite_performance_score DOUBLE PRECISION NOT NULL,
    evaluator_role TEXT NOT NULL DEFAULT 'EXEC_CHRO',
    recommendation TEXT NOT NULL DEFAULT 'RETAIN',
    mathematical_proof_json JSON NOT NULL,
    is_sealed INTEGER NOT NULL DEFAULT 1,
    sealed_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employee_reporting_relationships (
    relationship_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    manager_employee_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL DEFAULT 'SOLID_LINE',
    effective_from DOUBLE PRECISION NOT NULL,
    effective_to DOUBLE PRECISION,
    delegation_scope JSON,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE,
    FOREIGN KEY (manager_employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS employee_sop_assignments (
    assignment_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    position_id TEXT NOT NULL,
    sop_version_id TEXT NOT NULL,
    assignment_status TEXT NOT NULL DEFAULT 'ACTIVE',
    compliance_score DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    total_executions INTEGER NOT NULL DEFAULT 0,
    failed_executions INTEGER NOT NULL DEFAULT 0,
    last_executed_at DOUBLE PRECISION,
    assigned_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE,
    FOREIGN KEY (sop_version_id) REFERENCES sop_versions(version_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS employee_tasks (
    task_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    title TEXT NOT NULL,
    assigned_employee_id TEXT NOT NULL,
    delegator_employee_id TEXT NOT NULL,
    parent_task_id TEXT,
    sop_version_id TEXT,
    task_order INTEGER NOT NULL DEFAULT 1,
    dependency_task_ids JSON NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    risk_level TEXT NOT NULL DEFAULT 'LOW',
    evidence_receipt_id TEXT,
    started_at DOUBLE PRECISION,
    completed_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (mission_id) REFERENCES corporate_missions(mission_id) ON DELETE CASCADE,
    FOREIGN KEY (assigned_employee_id) REFERENCES corporate_employees(employee_id) ON DELETE RESTRICT,
    FOREIGN KEY (parent_task_id) REFERENCES employee_tasks(task_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS kpi_measurements (
    measurement_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    kpi_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    mission_id TEXT,
    measured_value DOUBLE PRECISION NOT NULL,
    counter_metric_value DOUBLE PRECISION,
    anti_gaming_passed INTEGER NOT NULL DEFAULT 1,
    variance_percentage DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    score_contribution DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    raw_evidence_json JSON NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    measured_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (kpi_id) REFERENCES kpi_definitions(kpi_id) ON DELETE CASCADE,
    FOREIGN KEY (employee_id) REFERENCES corporate_employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS workforce_requisitions (
    requisition_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    department_id TEXT NOT NULL,
    requested_position_title TEXT NOT NULL,
    requesting_executive_role TEXT NOT NULL,
    justification TEXT NOT NULL,
    gap_analysis_evidence JSON NOT NULL,
    proposed_monthly_budget_usd DOUBLE PRECISION NOT NULL DEFAULT 200.0,
    target_agent_template_id TEXT,
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    chro_decision_notes TEXT,
    approved_position_id TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (department_id) REFERENCES corporate_departments(department_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pilot_organizations (
    tenant_id TEXT PRIMARY KEY,
    org_name TEXT NOT NULL,
    contact_email TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    registered_at DOUBLE PRECISION NOT NULL,
    metadata JSON,
    FOREIGN KEY(tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assistant_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    session_id TEXT,
    kind TEXT NOT NULL DEFAULT 'research',
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    workspace_mode TEXT NOT NULL DEFAULT 'PERSONAL',
    status TEXT NOT NULL DEFAULT 'QUEUED',
    progress DOUBLE PRECISION NOT NULL DEFAULT 0,
    step TEXT NOT NULL DEFAULT 'Queued',
    steps JSON,
    result JSON,
    citations JSON,
    error TEXT,
    notification_seen INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    finished_at DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS assistant_messages (
    message_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    sender TEXT NOT NULL, -- 'user', 'assistant', 'system'
    workspace_mode TEXT NOT NULL DEFAULT 'PERSONAL', -- 'PERSONAL', 'COMPANY'
    content TEXT NOT NULL,
    intent_category TEXT, -- 'PERSONAL_TASK', 'COMPANY_DELEGATION', 'DOCUMENT_REQUEST', 'MEETING_REQUEST', 'INFORMATIONAL'
    deliverables JSON,
    citations JSON,
    timestamp DOUBLE PRECISION NOT NULL,
    FOREIGN KEY(tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assistant_generated_documents (
    doc_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    storage_boundary TEXT NOT NULL DEFAULT 'PERSONAL', -- 'PERSONAL', 'COMPANY'
    title TEXT NOT NULL,
    format TEXT NOT NULL, -- 'PDF', 'DOCX', 'XLSX', 'PPTX', 'CSV', 'JSON'
    category TEXT NOT NULL, -- 'REPORT', 'SUMMARY', 'FINANCIAL', 'CONTRACT', 'MEETING_MINUTES', 'MEMO', 'PRESENTATION', 'SPREADSHEET'
    file_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL,
    metadata JSON,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY(tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS coworker_background_missions (
    mission_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    initiator TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL,
    progress_percent DOUBLE PRECISION NOT NULL DEFAULT 0,
    current_stage TEXT NOT NULL DEFAULT 'INITIATED',
    subworkers_json TEXT NOT NULL DEFAULT '[]',
    runtimes_json TEXT NOT NULL DEFAULT '[]',
    deliverables_json TEXT NOT NULL DEFAULT '[]',
    evidence_id TEXT,
    notification_message TEXT,
    timeline_json TEXT NOT NULL DEFAULT '[]',
    human_control INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    completed_at DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS meeting_integrations (
    integration_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    meeting_id TEXT NOT NULL,
    schedule_id TEXT,
    provider TEXT NOT NULL DEFAULT 'GOOGLE_MEET', -- 'GOOGLE_MEET', 'INTERNAL_ROOM'
    meet_url TEXT NOT NULL,
    dial_in_info JSON,
    calendar_event_id TEXT,
    ai_representative_enabled INTEGER NOT NULL DEFAULT 1,
    statutory_disclosure_signed INTEGER NOT NULL DEFAULT 1,
    briefing_dossier_id TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    FOREIGN KEY(tenant_id) REFERENCES tenants(tenant_id) ON DELETE CASCADE
);
