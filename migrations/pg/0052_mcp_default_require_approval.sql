-- Step 2 Part B PR 2 follow-up: MCP tools without a declared action class MUST require approval (PG16).
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'mcp_pinned_tools'
    ) THEN
        ALTER TABLE mcp_pinned_tools
            ALTER COLUMN required_action_class SET DEFAULT 'EXTERNAL_API_WRITE';
        ALTER TABLE mcp_pinned_tools
            ADD COLUMN IF NOT EXISTS action_class_declared INTEGER NOT NULL DEFAULT 0;
        UPDATE mcp_pinned_tools
            SET required_action_class = 'EXTERNAL_API_WRITE',
                action_class_declared = 0
            WHERE required_action_class IS NULL
               OR btrim(required_action_class) = ''
               OR upper(btrim(required_action_class)) IN ('UNKNOWN', 'UNSPECIFIED');
        UPDATE mcp_pinned_tools
            SET required_action_class = 'EXTERNAL_API_WRITE'
            WHERE action_class_declared = 0
              AND upper(btrim(required_action_class)) = 'READ_INTERNAL';
    END IF;
END $$;
