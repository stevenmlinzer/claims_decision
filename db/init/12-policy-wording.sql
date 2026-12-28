-- Versioned test policy wording and auditable reviewer-confirmed policy links.
BEGIN;
CREATE TABLE IF NOT EXISTS claims.policy_wording_version (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_label TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE NOT NULL CHECK (effective_to >= effective_from),
    content TEXT NOT NULL CHECK (length(trim(content)) > 0),
    is_test BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS claims.claim_policy_confirmation (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id INT NOT NULL REFERENCES claims.claim(id),
    policy_id INT NOT NULL REFERENCES claims.mem_policy(id),
    wording_version_id BIGINT NOT NULL REFERENCES claims.policy_wording_version(id),
    vehicle_make TEXT NOT NULL,
    vehicle_model TEXT NOT NULL,
    vehicle_year INT NOT NULL,
    reason TEXT NOT NULL CHECK (reason ~ '[^[:space:]]' AND length(reason) <= 2000),
    source_fingerprint TEXT NOT NULL CHECK (source_fingerprint ~ '^[0-9a-f]{64}$'),
    source_snapshot JSONB NOT NULL CHECK (jsonb_typeof(source_snapshot) = 'object'),
    reviewer_sub TEXT NOT NULL,
    reviewer_email TEXT,
    confirmed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS claims.corporate_document_version (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_name TEXT NOT NULL,
    version_label TEXT NOT NULL,
    source_description TEXT NOT NULL CHECK (source_description ~ '[^[:space:]]'),
    content TEXT NOT NULL CHECK (length(trim(content)) > 0),
    effective_from DATE,
    effective_to DATE,
    is_test BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by TEXT NOT NULL,
    UNIQUE (document_name, version_label),
    CHECK (effective_from IS NULL OR effective_to IS NULL OR effective_to >= effective_from)
);
CREATE INDEX IF NOT EXISTS claim_policy_confirmation_latest_idx ON claims.claim_policy_confirmation (claim_id,id DESC);
CREATE TABLE IF NOT EXISTS claims.claim_policy_revocation (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    confirmation_id BIGINT NOT NULL REFERENCES claims.claim_policy_confirmation(id),
    reason TEXT NOT NULL CHECK (reason ~ '[^[:space:]]' AND length(reason) <= 2000),
    reviewer_sub TEXT NOT NULL,
    reviewer_email TEXT,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (confirmation_id)
);
ALTER TABLE claims.review_source_snapshot ADD COLUMN IF NOT EXISTS policy_context JSONB;
COMMENT ON TABLE claims.policy_wording_version IS 'Versioned source text; synthetic test wording is never authoritative for real claims.';
COMMENT ON TABLE claims.claim_policy_confirmation IS 'Reviewer-confirmed policy and wording candidates, with the claim and policy facts at confirmation.';
COMMIT;
