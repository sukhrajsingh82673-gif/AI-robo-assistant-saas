-- Rollback Step 11 Phase 4 Migration (SQLite / Common)
DROP TABLE IF EXISTS webhook_deliveries;
DROP TABLE IF EXISTS webhook_subscriptions;
DROP TABLE IF EXISTS connector_handoff_sessions;
DROP TABLE IF EXISTS agent_skills;
