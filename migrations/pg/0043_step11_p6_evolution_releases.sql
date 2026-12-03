-- Step 11 Phase 6: Additive Migration for Governed Evolution Releases (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS evolution_releases (
    release_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    component TEXT NOT NULL,
    version TEXT NOT NULL,
    proposal_id TEXT,
    failure_id TEXT,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    proposal_json TEXT NOT NULL DEFAULT '{}',
    metrics_before_json TEXT NOT NULL DEFAULT '{}',
    metrics_after_json TEXT NOT NULL DEFAULT '{}',
    rollback_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL,
    activated_at DOUBLE PRECISION,
    rolled_back_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_evolution_releases_component ON evolution_releases(component, created_at);
