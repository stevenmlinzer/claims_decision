-- Record reviewer-driven queue transitions without changing past decisions.
BEGIN;
CREATE UNIQUE INDEX IF NOT EXISTS claim_final_decision_id_claim_id_key
    ON claims.claim_final_decision (id, claim_id);
CREATE TABLE IF NOT EXISTS claims.claim_review_queue_event (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id INT NOT NULL REFERENCES claims.claim(id),
    event_type TEXT NOT NULL CHECK (event_type IN ('information_needed', 'ready_for_review', 'decision_recorded')),
    reason TEXT NOT NULL DEFAULT '' CHECK (length(reason) <= 2000),
    reviewer_sub TEXT NOT NULL CHECK (length(trim(reviewer_sub)) > 0),
    reviewer_email TEXT,
    final_decision_id BIGINT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT review_queue_reason_required CHECK (event_type <> 'information_needed' OR reason ~ '[^[:space:]]'),
    CONSTRAINT review_queue_decision_event CHECK ((event_type = 'decision_recorded') = (final_decision_id IS NOT NULL)),
    CONSTRAINT review_queue_decision_claim_fk FOREIGN KEY (final_decision_id, claim_id)
        REFERENCES claims.claim_final_decision (id, claim_id)
);
CREATE INDEX IF NOT EXISTS claim_review_queue_latest_idx
    ON claims.claim_review_queue_event (claim_id, id DESC);
COMMENT ON TABLE claims.claim_review_queue_event IS
    'Human review queue transitions and associated reasons. Prior final decisions remain recorded.';
COMMIT;
