-- Preserve the source versions available when a human review action is recorded.
BEGIN;
CREATE TABLE IF NOT EXISTS claims.review_source_snapshot (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id INT NOT NULL REFERENCES claims.claim(id),
    scope TEXT NOT NULL CHECK (scope IN ('claim', 'police_report')),
    evidence JSONB NOT NULL CHECK (jsonb_typeof(evidence) = 'array'),
    captured_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id, claim_id)
);
CREATE TABLE IF NOT EXISTS claims.review_source_document (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_id BIGINT NOT NULL,
    claim_id INT NOT NULL,
    source_document_id INT NOT NULL,
    evidence_id INT,
    damage_id INT,
    document_type TEXT NOT NULL,
    file_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    description TEXT,
    file_content BYTEA NOT NULL,
    content_sha256 TEXT NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    FOREIGN KEY (snapshot_id, claim_id) REFERENCES claims.review_source_snapshot(id, claim_id),
    UNIQUE (snapshot_id, source_document_id)
);
ALTER TABLE claims.police_investigation_review ADD COLUMN IF NOT EXISTS source_snapshot_id BIGINT;
ALTER TABLE claims.claim_final_decision ADD COLUMN IF NOT EXISTS source_snapshot_id BIGINT;
ALTER TABLE claims.claim_review_queue_event ADD COLUMN IF NOT EXISTS source_snapshot_id BIGINT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='claims.police_investigation_review'::regclass AND conname='police_review_snapshot_claim_fk') THEN
        ALTER TABLE claims.police_investigation_review ADD CONSTRAINT police_review_snapshot_claim_fk FOREIGN KEY (source_snapshot_id, claim_id) REFERENCES claims.review_source_snapshot(id, claim_id);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='claims.claim_final_decision'::regclass AND conname='final_decision_snapshot_claim_fk') THEN
        ALTER TABLE claims.claim_final_decision ADD CONSTRAINT final_decision_snapshot_claim_fk FOREIGN KEY (source_snapshot_id, claim_id) REFERENCES claims.review_source_snapshot(id, claim_id);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='claims.claim_review_queue_event'::regclass AND conname='queue_event_snapshot_claim_fk') THEN
        ALTER TABLE claims.claim_review_queue_event ADD CONSTRAINT queue_event_snapshot_claim_fk FOREIGN KEY (source_snapshot_id, claim_id) REFERENCES claims.review_source_snapshot(id, claim_id);
    END IF;
END $$;
COMMENT ON TABLE claims.review_source_snapshot IS 'Evidence available at a recorded review action. Does not assert each item was read.';
COMMENT ON TABLE claims.review_source_document IS 'Document bytes and metadata available at a recorded review action.';
COMMIT;
