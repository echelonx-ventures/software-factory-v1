-- Migration 010: providers, settings and plans, all managed in the admin panel

CREATE TABLE IF NOT EXISTS providers (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    kind TEXT NOT NULL,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    config JSONB NOT NULL,
    secrets TEXT NOT NULL,              -- JSON, encrypted with PII_ENCRYPTION_KEY
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    position INTEGER NOT NULL,          -- lowest is tried first
    tested_at TIMESTAMPTZ,
    test_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_providers_kind ON providers(kind, position);

CREATE TABLE IF NOT EXISTS platform_settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS plans (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_monthly NUMERIC(12,2) NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'USD',
    builds INTEGER,                     -- per month; NULL means unlimited
    tokens_k INTEGER,                   -- thousands per month; NULL means unlimited
    api_requests INTEGER,               -- per month; NULL means unlimited
    features JSONB NOT NULL DEFAULT '[]',
    is_public BOOLEAN NOT NULL DEFAULT TRUE,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    position INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_plans_one_default ON plans(is_default) WHERE is_default;

-- A starting point to edit; prices are the ones the home page advertised
INSERT INTO plans (code, name, price_monthly, builds, features, is_default, position) VALUES
    ('starter', 'Starter', 0, 3, '["Community support"]', TRUE, 1),
    ('pro', 'Pro', 49, 50, '["Priority support"]', FALSE, 2),
    ('enterprise', 'Enterprise', 199, 200, '["Dedicated support"]', FALSE, 3)
ON CONFLICT (code) DO NOTHING;

UPDATE organizations SET plan = 'starter' WHERE plan NOT IN (SELECT code FROM plans);
