-- Step 11 Phase 6: Additive Migration for Governed Evolution Releases (SQLite / Common)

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
    created_at REAL NOT NULL,
    activated_at REAL,
    rolled_back_at REAL
);

CREATE INDEX IF NOT EXISTS idx_evolution_releases_component ON evolution_releases(component, created_at);
