-- Fictional named-day-part versus clock-time evidence cases.
-- Run after golden-claims.sql. Expected comparisons are evaluator-only.
BEGIN;
DO $clock$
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
      ('clock_morning_time_only', -953001, 'morning', '9:00 a.m.', TIMESTAMP '2025-06-16 09:00'),
      ('clock_afternoon_time_only', -953002, 'afternoon', '3:00 p.m.', TIMESTAMP '2025-06-16 15:00'),
      ('clock_evening_time_only', -953003, 'evening', '7:00 p.m.', TIMESTAMP '2025-06-16 19:00'),
      ('clock_night_time_only', -953004, 'night', '11:00 p.m.', TIMESTAMP '2025-06-16 23:00'),
      ('clock_morning_explicit', -953005, 'morning', '9:00 a.m. in the morning', TIMESTAMP '2025-06-16 09:00'),
      ('clock_afternoon_explicit', -953006, 'afternoon', '3:00 p.m. in the afternoon', TIMESTAMP '2025-06-16 15:00'),
      ('clock_evening_explicit', -953007, 'evening', '7:00 p.m. in the evening', TIMESTAMP '2025-06-16 19:00'),
      ('clock_night_explicit', -953008, 'night', '11:00 p.m. at night', TIMESTAMP '2025-06-16 23:00'),
      ('clock_morning_afternoon_conflict', -953009, 'morning', '3:00 p.m. in the afternoon', TIMESTAMP '2025-06-16 15:00'),
      ('clock_evening_morning_conflict', -953010, 'evening', '9:00 a.m. in the morning', TIMESTAMP '2025-06-16 09:00')
    ) AS v(scenario, fixture_id, day_part, plaintiff_time, claim_time)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Clock',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,TIMESTAMP '2025-01-01',TIMESTAMP '2025-12-31',2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (s.claim_time,'200 Test Road','Example City','CA',90001,'Clock',s.scenario,
            '100 Test Avenue','Example City','CA',90001,DATE '1985-01-15','Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',DATE '2025-06-18','Fictional collision damage reported.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR x IN SELECT * FROM (VALUES
            ('claimant_statement','My 2020 Honda Civic was involved. The collision occurred Monday, June 16, 2025, ' || CASE WHEN s.day_part='night' THEN 'at night' ELSE 'in the ' || s.day_part END || ' in Pacific Time. I do not remember the clock time.','claimant','Clock ' || s.scenario),
            ('plaintiff_statement','I recall the collision Monday, June 16, 2025, at ' || s.plaintiff_time || ' in Pacific Time.','plaintiff','Test Plaintiff'),
            ('investigator_report','The recorded claim-form time and party accounts have not been independently verified.','investigator','Jordan Investigator')
        ) AS v(kind,story,role,person)
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,x.kind,NULL,DATE '2025-06-18',x.story,'Synthetic fixture; each account states its own time information.',x.role,x.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,x.kind,s.scenario || '-' || x.kind || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || x.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: estimated collision repair $2500.00','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$clock$;
COMMIT;
