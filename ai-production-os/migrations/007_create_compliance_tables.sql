-- Migration 007: GDPR/CCPA Compliance Tables
-- Adds support for data deletion requests, data export requests,
-- consent management, and privacy audit logging.

-- ---------------------------------------------------------------------------
-- Deletion Requests (GDPR Article 17 - Right to be Forgotten)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS deletion_requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    -- pending, processing, completed, failed
    scheduled_at TIMESTAMP,
    completed_at TIMESTAMP,
    requested_by UUID REFERENCES users(id) ON DELETE SET NULL,
    reason TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_deletion_requests_user ON deletion_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_deletion_requests_status ON deletion_requests(status);
CREATE INDEX IF NOT EXISTS idx_deletion_requests_scheduled ON deletion_requests(scheduled_at);

-- ---------------------------------------------------------------------------
-- Data Export Requests (GDPR Article 20 - Data Portability)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS data_export_requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    format TEXT NOT NULL DEFAULT 'json',
    status TEXT NOT NULL DEFAULT 'pending',
    -- pending, processing, completed, failed
    file_path TEXT,
    expires_at TIMESTAMP NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_data_export_requests_user ON data_export_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_data_export_requests_status ON data_export_requests(status);
CREATE INDEX IF NOT EXISTS idx_data_export_requests_expires ON data_export_requests(expires_at);

-- ---------------------------------------------------------------------------
-- Consent Records (GDPR Article 7 - Conditions for Consent)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS consents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    consent_type TEXT NOT NULL,
    -- marketing, analytics, data_processing, cookies
    granted BOOLEAN NOT NULL DEFAULT TRUE,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_consents_user ON consents(user_id);
CREATE INDEX IF NOT EXISTS idx_consents_type ON consents(consent_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_consents_user_type
    ON consents(user_id, consent_type)
    WHERE granted = TRUE;

CREATE TRIGGER set_updated_at_consents BEFORE UPDATE ON consents
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ---------------------------------------------------------------------------
-- Privacy Audit Log (tracking all privacy-related actions)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS privacy_audit (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    action TEXT NOT NULL,
    -- export, deletion, consent_change, data_access
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    performed_by UUID REFERENCES users(id) ON DELETE SET NULL,
    details JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_privacy_audit_user ON privacy_audit(user_id);
CREATE INDEX IF NOT EXISTS idx_privacy_audit_action ON privacy_audit(action);
CREATE INDEX IF NOT EXISTS idx_privacy_audit_created ON privacy_audit(created_at DESC);

-- ---------------------------------------------------------------------------
-- Cookie Preferences (for cookie consent management)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cookie_preferences (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    necessary BOOLEAN NOT NULL DEFAULT TRUE,
    analytics BOOLEAN NOT NULL DEFAULT FALSE,
    marketing BOOLEAN NOT NULL DEFAULT FALSE,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE(user_id)
);

CREATE TRIGGER set_updated_at_cookie_preferences BEFORE UPDATE ON cookie_preferences
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
