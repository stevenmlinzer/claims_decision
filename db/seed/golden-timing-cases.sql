-- Fictional evidence timing cases. Run after golden-claims.sql.
-- Scenario expectations are kept in the evaluation guide, not in claim records.
BEGIN;
DO $timing$
DECLARE
    s RECORD;
    x RECORD;
    claim_key INT;
    damage_key INT;
    evidence_key INT;
BEGIN
    IF to_regclass('test_fixtures.golden_claims') IS NULL THEN
        RAISE EXCEPTION 'Load golden-claims.sql first';
    END IF;
    FOR s IN SELECT * FROM (VALUES
      ('timing_agree_morning', -952001, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Monday, June 16, 2025, in the morning in Pacific Time.'),
      ('timing_agree_noon', -952002, 'The collision was Monday, June 16, 2025, at noon in Pacific Time.', 'I recall the collision Monday, June 16, 2025, at noon in Pacific Time.'),
      ('timing_agree_afternoon', -952003, 'The collision was Monday, June 16, 2025, in the afternoon in Pacific Time.', 'I recall the collision Monday, June 16, 2025, in the afternoon in Pacific Time.'),
      ('timing_agree_night', -952004, 'The collision was Monday, June 16, 2025, at night in Pacific Time.', 'I recall the collision Monday, June 16, 2025, at night in Pacific Time.'),
      ('timing_different_weekday', -952005, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Tuesday, June 17, 2025, in the morning in Pacific Time.'),
      ('timing_different_daypart', -952006, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Monday, June 16, 2025, at night in Pacific Time.'),
      ('timing_different_week', -952007, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Monday, June 23, 2025, in the morning in Pacific Time.'),
      ('timing_different_year', -952008, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Monday, June 17, 2024, in the morning in Pacific Time.'),
      ('timing_missing_daypart', -952009, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision Monday, June 16, 2025, in Pacific Time, but I cannot remember the time of day.'),
      ('timing_missing_week_year', -952010, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'I recall the collision was on a Monday morning in Pacific Time, but I do not remember which week or year.'),
      ('timing_unclear_noon', -952011, 'The collision was Monday, June 16, 2025, at noon in Pacific Time.', 'I recall the collision Monday, June 16, 2025, around lunchtime in Pacific Time; I cannot remember the clock time.'),
      ('timing_internal_weekday_conflict', -952012, 'The collision was Monday, June 16, 2025, in the morning in Pacific Time.', 'My notes say Monday, June 17, 2025, in the morning in Pacific Time; I am unsure whether the weekday or date is right.')
    ) AS v(scenario, fixture_id, claimant_story, plaintiff_story)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Timing',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,TIMESTAMP '2025-01-01',TIMESTAMP '2025-12-31',2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (CASE WHEN s.scenario IN ('timing_agree_noon','timing_unclear_noon') THEN TIMESTAMP '2025-06-16 12:00' WHEN s.scenario='timing_agree_afternoon' THEN TIMESTAMP '2025-06-16 15:00' WHEN s.scenario='timing_agree_night' THEN TIMESTAMP '2025-06-16 21:00' ELSE TIMESTAMP '2025-06-16 09:00' END,'200 Test Road','Example City','CA',90001,'Timing',s.scenario,
            '100 Test Avenue','Example City','CA',90001,DATE '1985-01-15','Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',DATE '2025-06-18','Fictional collision damage reported.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR x IN SELECT * FROM (VALUES
            ('claimant_statement','My 2020 Honda Civic was involved. ' || s.claimant_story,'claimant','Timing ' || s.scenario),
            ('plaintiff_statement',s.plaintiff_story,'plaintiff','Test Plaintiff'),
            ('investigator_report','The recorded claim-form time and party accounts must be checked independently; the form alone does not establish when the collision occurred.','investigator','Jordan Investigator')
        ) AS v(kind,story,role,person)
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,x.kind,NULL,DATE '2025-06-18',x.story,'Synthetic fixture; account time is stated in its text.',x.role,x.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,x.kind,s.scenario || '-' || x.kind || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || x.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: estimated collision repair $2500.00','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$timing$;
COMMIT;
