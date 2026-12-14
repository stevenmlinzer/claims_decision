-- Human final coverage decisions. Run after claim assessments and police review migration.
BEGIN;
CREATE UNIQUE INDEX IF NOT EXISTS claim_assessment_id_claim_id_key ON claims.claim_assessment (id, claim_id);
CREATE TABLE IF NOT EXISTS claims.claim_final_decision (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id INT NOT NULL,
    assessment_id BIGINT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('cover','do_not_cover')),
    reviewer_sub TEXT NOT NULL CHECK (length(trim(reviewer_sub)) > 0),
    reviewer_email TEXT,
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
    police_review_snapshot JSONB NOT NULL CHECK (jsonb_typeof(police_review_snapshot)='array'),
    review_fingerprint TEXT NOT NULL CHECK (review_fingerprint ~ '^[0-9a-f]{64}$'),
    decided_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT final_decision_assessment_claim_fk FOREIGN KEY (assessment_id,claim_id)
        REFERENCES claims.claim_assessment (id,claim_id)
);
CREATE INDEX IF NOT EXISTS claim_final_decision_latest_idx ON claims.claim_final_decision (claim_id,id DESC);
COMMENT ON TABLE claims.claim_final_decision IS
    'Human coverage decisions associated with an assessment and a snapshot of police investigation reviews.';
COMMIT;
