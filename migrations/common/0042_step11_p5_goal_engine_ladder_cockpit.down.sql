-- Rollback Step 11 Phase 5 Migration (SQLite / Common)

DROP TABLE IF EXISTS owner_cockpit_snapshots;
DROP TABLE IF EXISTS autonomy_ladder_events;
DROP TABLE IF EXISTS autonomy_ladder_state;
DROP TABLE IF EXISTS payment_intents;
DROP TABLE IF EXISTS goal_variance_reports;
DROP TABLE IF EXISTS goal_task_events;
DROP TABLE IF EXISTS goal_tasks;
DROP TABLE IF EXISTS goal_plans;
DROP TABLE IF EXISTS owner_goals;
