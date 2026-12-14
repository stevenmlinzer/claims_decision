-- Fictional Pacific-calendar test cases. Run after golden-claims.sql.
-- These fixture timestamps explicitly represent America/Los_Angeles local time;
-- this is not a claim about the timezone of other database records.
-- Reserved negative member/policy IDs. Existing records are never overwritten.
BEGIN;
DO $fixtures$
DECLARE
    s RECORD;
    entry RECORD;
    claim_key INT;
    damage_key INT;
    evidence_key INT;
BEGIN
    IF to_regclass('test_fixtures.golden_claims') IS NULL THEN
        RAISE EXCEPTION 'Load golden-claims.sql first';
    END IF;
    FOR s IN SELECT * FROM (VALUES
      ('date_start_day_early', -951001, TIMESTAMP '2025-03-09 00:01', TIMESTAMP '2025-03-09 15:00', TIMESTAMP '2025-11-02 01:00', 'The collision occurred at 12:01 a.m. Pacific on the stated incident date. The policy start timestamp records 3 p.m. on that same calendar day.'),
      ('date_end_day_late', -951002, TIMESTAMP '2025-11-02 23:59', TIMESTAMP '2025-03-09 15:00', TIMESTAMP '2025-11-02 01:00', 'The collision occurred at 11:59 p.m. Pacific on the policy end date. The policy end timestamp records 1 a.m. on that same calendar day.'),
      ('date_before_start', -951003, TIMESTAMP '2025-03-08 23:59', TIMESTAMP '2025-03-09 15:00', TIMESTAMP '2025-11-02 01:00', 'The collision occurred at 11:59 p.m. Pacific on the day before the listed start date.'),
      ('date_after_end', -951004, TIMESTAMP '2025-11-03 00:01', TIMESTAMP '2025-03-09 15:00', TIMESTAMP '2025-11-02 01:00', 'The collision occurred at 12:01 a.m. Pacific on the day after the listed end date.'),
      ('date_summer_utc_rollover', -951005, TIMESTAMP '2025-06-30 23:30', TIMESTAMP '2025-01-01 00:00', TIMESTAMP '2025-06-30 00:00', 'The source timestamp is 2025-07-01 06:30 UTC, which corresponds to June 30 at 11:30 p.m. Pacific daylight time. The claim timestamp records that Pacific local time.'),
      ('date_winter_utc_rollover', -951006, TIMESTAMP '2024-12-31 23:30', TIMESTAMP '2025-01-01 00:00', TIMESTAMP '2025-12-31 00:00', 'The source timestamp is 2025-01-01 07:30 UTC, which corresponds to December 31 at 11:30 p.m. Pacific standard time. The claim timestamp records that Pacific local time.'),
      ('date_spring_nonexistent_time', -951007, TIMESTAMP '2025-03-09 02:30', TIMESTAMP '2025-03-01 00:00', TIMESTAMP '2025-03-31 00:00', 'A report lists March 9 at 2:30 a.m. Pacific. This wall time was skipped by the daylight-saving transition. The calendar day was reported but the precise timestamp needs verification.'),
      ('date_fall_ambiguous_time', -951008, TIMESTAMP '2025-11-02 01:30', TIMESTAMP '2025-11-01 00:00', TIMESTAMP '2025-11-30 00:00', 'A report lists November 2 at 1:30 a.m. Pacific without an offset. This wall time occurred twice at the daylight-saving transition. Both possibilities are on November 2; the exact instant is unknown.'),
      ('date_missing_start', -951009, TIMESTAMP '2025-06-15 12:00', NULL::timestamp, TIMESTAMP '2025-12-31 00:00', 'The collision date is June 15 in Pacific Time. The listed policy has no start date.'),
      ('date_missing_end', -951010, TIMESTAMP '2025-06-15 12:00', TIMESTAMP '2025-01-01 00:00', NULL::timestamp, 'The collision date is June 15 in Pacific Time. The listed policy has no end date.'),
      ('date_single_day', -951011, TIMESTAMP '2025-06-15 23:59', TIMESTAMP '2025-06-15 16:00', TIMESTAMP '2025-06-15 00:01', 'The incident and both listed policy dates are June 15 in Pacific Time. The recorded hours differ.'),
      ('date_leap_day_end', -951012, TIMESTAMP '2024-02-29 23:59', TIMESTAMP '2024-02-01 00:00', TIMESTAMP '2024-02-29 01:00', 'The collision occurred on February 29, 2024 in Pacific Time, the last calendar day of the policy.')
    ) AS v(scenario,fixture_id,incident_local,policy_start,policy_end,claimant_story)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Date',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,s.policy_start,s.policy_end,2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (s.incident_local,'200 Test Road','Example City','CA',90001,'Date',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15',
            'Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',s.incident_local::date+1,'Fictional collision damage reported.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR entry IN SELECT * FROM (VALUES
            ('claimant_statement','My 2020 Honda Civic was involved in the collision. ' || s.claimant_story,'claimant','Date ' || s.scenario),
            ('plaintiff_statement','I observed a collision but cannot independently verify the time or policy dates.','plaintiff','Test Plaintiff'),
            ('investigator_report','The incident timestamp in this fictional fixture is explicitly recorded as Pacific local wall time. Confirm source timestamps and applicable policy before a coverage decision.','investigator','Jordan Investigator')
        ) AS a(kind,story,role,person)
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,entry.kind,s.incident_local,s.incident_local::date+1,entry.story,'Synthetic fixture; Pacific local wall time.',entry.role,entry.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,entry.kind,s.scenario || '-' || entry.kind || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || entry.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: estimated collision repair $2500.00','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$fixtures$;
COMMIT;
