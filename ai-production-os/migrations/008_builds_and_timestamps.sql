-- Migration 008: build tracking, session details, timezone-aware timestamps

-- The application always works with timezone-aware datetimes. Existing values
-- were written by a UTC server clock, so they are interpreted as UTC.
DO $$
DECLARE
    col RECORD;
BEGIN
    FOR col IN
        SELECT c.table_name, c.column_name
        FROM information_schema.columns c
        JOIN information_schema.tables t
          ON t.table_schema = c.table_schema AND t.table_name = c.table_name
        WHERE c.table_schema = 'public'
          AND t.table_type = 'BASE TABLE'
          AND c.data_type = 'timestamp without time zone'
          AND c.table_name <> 'schema_migrations'
    LOOP
        EXECUTE format(
            'ALTER TABLE %I ALTER COLUMN %I TYPE TIMESTAMPTZ USING %I AT TIME ZONE ''UTC''',
            col.table_name, col.column_name, col.column_name
        );
    END LOOP;
END $$;

-- Sessions: columns the session manager writes
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_active TIMESTAMPTZ;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS device TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ip_address TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_agent TEXT;

-- Projects: state of the current (latest) build
ALTER TABLE projects ADD COLUMN IF NOT EXISTS build_id UUID;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS build_error TEXT;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS build_started_at TIMESTAMPTZ;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS build_finished_at TIMESTAMPTZ;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS build_heartbeat_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_projects_active_builds
    ON projects(status) WHERE status IN ('queued', 'building');
