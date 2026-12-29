-- Phase A finding #7: Add tenant_id and company_id columns to enterprise_killswitch_matrix (additive)
CREATE TABLE IF NOT EXISTS enterprise_killswitch_matrix (
    switch_id TEXT PRIMARY KEY,
    level TEXT NOT NULL,
    target_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT '*',
    company_id TEXT NOT NULL DEFAULT '*',
    reason TEXT NOT NULL,
    activated_by TEXT NOT NULL,
    activated_at DOUBLE PRECISION NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    deactivated_at DOUBLE PRECISION,
    deactivated_by TEXT
);

ALTER TABLE enterprise_killswitch_matrix
    ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT '*';
ALTER TABLE enterprise_killswitch_matrix
    ADD COLUMN IF NOT EXISTS company_id TEXT NOT NULL DEFAULT '*';

CREATE INDEX IF NOT EXISTS idx_ks_level ON enterprise_killswitch_matrix(level, target_id, is_active);
CREATE INDEX IF NOT EXISTS idx_ks_tenant_active ON enterprise_killswitch_matrix(tenant_id, is_active);
