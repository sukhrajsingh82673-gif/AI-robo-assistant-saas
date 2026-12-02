-- Rollback Step 11 Phase 2 Migration (PostgreSQL 16)
DROP POLICY IF EXISTS adk_sessions_tenant_isolation ON adk_sessions;
DROP TABLE IF EXISTS adk_sessions;
DROP TABLE IF EXISTS llm_model_registry;
