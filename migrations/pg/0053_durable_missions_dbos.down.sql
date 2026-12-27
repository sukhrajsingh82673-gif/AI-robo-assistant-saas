-- Rollback for 0053_durable_missions_dbos.sql
DROP TABLE IF EXISTS durable_mission_leases;
DROP TABLE IF EXISTS durable_mission_steps;
DROP TABLE IF EXISTS durable_missions;
