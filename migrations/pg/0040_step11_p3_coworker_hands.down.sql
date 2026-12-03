-- Rollback Step 11 Phase 3 Migration (PostgreSQL 16)
DROP POLICY IF EXISTS assistant_undo_snapshots_tenant_isolation ON assistant_undo_snapshots;
DROP POLICY IF EXISTS assistant_memory_tenant_isolation ON assistant_memory;
DROP POLICY IF EXISTS host_seen_nonces_tenant_isolation ON host_seen_nonces;
ALTER TABLE assistant_memory DROP COLUMN IF EXISTS confidence;
ALTER TABLE assistant_memory DROP COLUMN IF EXISTS source_url;
ALTER TABLE assistant_memory DROP COLUMN IF EXISTS source_ref;
DROP TABLE IF EXISTS assistant_undo_snapshots;
DROP TABLE IF EXISTS host_seen_nonces;
