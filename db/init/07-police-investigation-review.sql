-- Append-only review events. Run after 04-claim-documents.sql.
BEGIN;
CREATE TABLE IF NOT EXISTS claims.police_investigation_review (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id INT NOT NULL,
    evidence_id INT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('approved', 'withdrawn')),
    reviewer_sub TEXT NOT NULL CHECK (length(trim(reviewer_sub)) > 0),
    reviewer_email TEXT,
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
    evidence_fingerprint TEXT NOT NULL CHECK (evidence_fingerprint ~ '^[0-9a-f]{64}$'),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT police_review_evidence_claim_fk FOREIGN KEY (evidence_id, claim_id)
        REFERENCES claims.claim_evidence (id, claim_id)
);
CREATE INDEX IF NOT EXISTS police_review_evidence_latest_idx
    ON claims.police_investigation_review (evidence_id, id DESC);
COMMENT ON TABLE claims.police_investigation_review IS
    'Human review events for a specific police evidence item and its linked documents; not a final coverage decision.';
COMMIT;
