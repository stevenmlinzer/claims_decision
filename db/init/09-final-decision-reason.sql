-- Require a nonblank rationale on future final decisions without altering history.
BEGIN;
DO $migration$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='claims.claim_final_decision'::regclass
          AND conname='claim_final_decision_reason_required'
    ) THEN
        ALTER TABLE claims.claim_final_decision
            ADD CONSTRAINT claim_final_decision_reason_required
            CHECK (note ~ '[^[:space:]]') NOT VALID;
    END IF;
END;
$migration$;
COMMENT ON CONSTRAINT claim_final_decision_reason_required ON claims.claim_final_decision IS
    'Enforced for new and updated decisions; existing decisions remain unchanged pending review.';
COMMIT;
