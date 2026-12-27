-- Rollback for 0052_mcp_default_require_approval.sql
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'mcp_pinned_tools'
    ) THEN
        ALTER TABLE mcp_pinned_tools
            ALTER COLUMN required_action_class SET DEFAULT 'READ_INTERNAL';
        ALTER TABLE mcp_pinned_tools
            DROP COLUMN IF EXISTS action_class_declared;
    END IF;
END $$;
