-- Rollback for 0051_step2_action_permissions.sql (additive columns on action_approvals kept intact)
DROP POLICY IF EXISTS tenant_isolation_email_drafts ON email_drafts;
DROP TABLE IF EXISTS email_drafts;
DROP POLICY IF EXISTS tenant_isolation_action_permission_usage ON action_permission_usage;
DROP TABLE IF EXISTS action_permission_usage;
DROP POLICY IF EXISTS tenant_isolation_action_permission_policies ON action_permission_policies;
DROP TABLE IF EXISTS action_permission_policies;
