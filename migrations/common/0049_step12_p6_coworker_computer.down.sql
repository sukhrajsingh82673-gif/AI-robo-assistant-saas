-- Rollback migration 0049 (SQLite / common)
DROP TABLE IF EXISTS self_improvement_proposals;
DROP TABLE IF EXISTS coworker_node_screenshots;
DROP TABLE IF EXISTS coworker_node_tasks;
DROP TABLE IF EXISTS coworker_node_nonces;
DROP TABLE IF EXISTS coworker_pairing_lockouts;
DROP TABLE IF EXISTS coworker_pairing_codes;
DROP TABLE IF EXISTS coworker_nodes;
