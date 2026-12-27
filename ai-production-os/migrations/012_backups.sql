-- Migration 012: backup history and requests, shown in the admin panel

CREATE TABLE IF NOT EXISTS backups (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    status TEXT NOT NULL CHECK (status IN ('requested', 'running', 'done', 'failed')),
    file_name TEXT,
    size BIGINT,
    copies JSONB NOT NULL DEFAULT '[]',     -- names of the storage providers that have a copy
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_backups_created ON backups(created_at DESC);
