-- Migration 014: tell customers about each payment once

-- Set in the transaction that lets the email go out. Payments from before this existed count as announced.
ALTER TABLE payments ADD COLUMN IF NOT EXISTS announced BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE payments ALTER COLUMN announced SET DEFAULT FALSE;
