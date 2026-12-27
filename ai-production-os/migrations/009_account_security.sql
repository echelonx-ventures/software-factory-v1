-- Migration 009: account security

-- Set once the user has proven they control the address (password reset email,
-- or a verified address from Google/GitHub)
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ;

-- Provider tokens were stored in plain text and never used
UPDATE oauth_accounts SET access_token = NULL, refresh_token = NULL;
