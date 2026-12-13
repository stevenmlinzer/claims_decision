-- Vehicle details considered in an assessment; existing rows remain unchanged.
BEGIN;
ALTER TABLE claims.claim_assessment
    ADD COLUMN IF NOT EXISTS vehicle_make TEXT,
    ADD COLUMN IF NOT EXISTS vehicle_model TEXT,
    ADD COLUMN IF NOT EXISTS vehicle_year INT;

COMMENT ON COLUMN claims.claim_assessment.vehicle_make IS
    'Make of the vehicle considered in this assessment, when known.';
COMMENT ON COLUMN claims.claim_assessment.vehicle_model IS
    'Model of the vehicle considered in this assessment, when known.';
COMMENT ON COLUMN claims.claim_assessment.vehicle_year IS
    'Model year of the vehicle considered in this assessment, when known.';
COMMIT;
