-- Migration 011: paid subscriptions and payment history

CREATE TABLE IF NOT EXISTS subscriptions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
    plan TEXT NOT NULL,
    amount NUMERIC(12,2) NOT NULL,      -- agreed price per month; later price changes don't affect it
    currency TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'active', 'past_due', 'ended')),
    checkout_id TEXT,                   -- the provider's id of the checkout, if it has one
    external_id TEXT,                   -- the provider's id of the subscription
    checkout_url TEXT,
    period_end TIMESTAMPTZ,
    cancel_at_period_end BOOLEAN NOT NULL DEFAULT FALSE,
    superseded BOOLEAN NOT NULL DEFAULT FALSE,  -- replaced by a newer one; must be cancelled
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    synced_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_subscriptions_org ON subscriptions(org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_subscriptions_open ON subscriptions(status) WHERE status <> 'ended';
CREATE INDEX IF NOT EXISTS idx_subscriptions_external ON subscriptions(external_id);

CREATE TABLE IF NOT EXISTS payments (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    subscription_id UUID NOT NULL REFERENCES subscriptions(id) ON DELETE RESTRICT,
    external_id TEXT NOT NULL,
    amount NUMERIC(12,2) NOT NULL,
    currency TEXT NOT NULL,
    paid_at TIMESTAMPTZ NOT NULL,
    receipt_url TEXT,
    UNIQUE (subscription_id, external_id)
);
