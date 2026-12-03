-- Step 11 Phase 5: Additive Migration for Owner Goal Engine, Autonomy Ladder & Owner Cockpit (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS owner_goals (
    goal_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    title TEXT NOT NULL,
    objective TEXT NOT NULL DEFAULT '',
    metric TEXT NOT NULL DEFAULT 'revenue',
    target_value DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    deadline TEXT,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    autonomy_level TEXT NOT NULL DEFAULT 'A1',
    created_by TEXT NOT NULL DEFAULT 'owner',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS goal_plans (
    plan_id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    steps_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS goal_tasks (
    task_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    goal_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    task_type TEXT NOT NULL DEFAULT 'generic',
    requires_evidence INTEGER NOT NULL DEFAULT 0,
    evidence_ref TEXT,
    owner_type TEXT NOT NULL DEFAULT 'AI_EMPLOYEE',
    status TEXT NOT NULL DEFAULT 'PENDING',
    blockers_json TEXT NOT NULL DEFAULT '[]',
    idempotency_key TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS goal_task_events (
    event_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS goal_variance_reports (
    report_id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL,
    plan_id TEXT,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    target_value DOUBLE PRECISION NOT NULL,
    actual_value DOUBLE PRECISION NOT NULL,
    variance_abs DOUBLE PRECISION NOT NULL,
    variance_pct DOUBLE PRECISION,
    status TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS payment_intents (
    payment_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    vendor_id TEXT NOT NULL,
    invoice_ref TEXT NOT NULL,
    amount DOUBLE PRECISION NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PAID',
    created_at DOUBLE PRECISION NOT NULL,
    UNIQUE (tenant_id, company_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS autonomy_ladder_state (
    tenant_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    level_code TEXT NOT NULL DEFAULT 'A0',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant_id, employee_id)
);

CREATE TABLE IF NOT EXISTS autonomy_ladder_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    from_level TEXT,
    to_level TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS owner_cockpit_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    cash DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    revenue DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    expenses DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    profit DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    forecast DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    kpis_json TEXT NOT NULL DEFAULT '{}',
    risks_json TEXT NOT NULL DEFAULT '[]',
    decisions_json TEXT NOT NULL DEFAULT '[]',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_owner_goals_scope ON owner_goals(tenant_id, company_id, status);
CREATE INDEX IF NOT EXISTS idx_goal_tasks_plan ON goal_tasks(plan_id, seq);
CREATE INDEX IF NOT EXISTS idx_payment_intents_natural ON payment_intents(tenant_id, company_id, vendor_id, invoice_ref, amount, currency);
CREATE INDEX IF NOT EXISTS idx_ladder_events_emp ON autonomy_ladder_events(tenant_id, employee_id, created_at);
CREATE INDEX IF NOT EXISTS idx_cockpit_scope ON owner_cockpit_snapshots(tenant_id, company_id, created_at);
