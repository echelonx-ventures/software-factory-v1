-- Migration 013: email confirmation codes, tax and invoices

CREATE TABLE IF NOT EXISTS email_codes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_email_codes_user ON email_codes(user_id, created_at DESC);

-- Which taxes a customer pays, by place. '' means any country, or any region of the country.
CREATE TABLE IF NOT EXISTS tax_rules (
    country TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    taxes JSONB NOT NULL DEFAULT '[]',              -- [{"name": "CGST", "percent": "9"}]
    reverse_charge BOOLEAN NOT NULL DEFAULT FALSE,  -- customers with a tax number pay the tax themselves
    note TEXT NOT NULL DEFAULT '',                  -- printed on the invoice
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (country, region)
);

-- Who invoices are addressed to
CREATE TABLE IF NOT EXISTS billing_details (
    org_id UUID PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    country TEXT NOT NULL,
    region TEXT NOT NULL DEFAULT '',
    tax_number TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- How the subscription's amount is made up; NULL when it was bought with tax turned off
ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS tax JSONB;

-- Invoices are numbered without gaps within a series, and never change
CREATE TABLE IF NOT EXISTS invoice_series (
    series TEXT PRIMARY KEY,
    last_number INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    payment_id UUID NOT NULL UNIQUE REFERENCES payments(id) ON DELETE RESTRICT,
    org_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    number TEXT NOT NULL UNIQUE,
    issued_on DATE NOT NULL,
    data JSONB NOT NULL,                            -- everything printed on it, as it was that day
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_invoices_issued ON invoices(issued_on);
