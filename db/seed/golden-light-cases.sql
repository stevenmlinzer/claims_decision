-- Fictional season and ambient-light cases. Run after golden-claims.sql.
-- Lighting assumptions and expected comparisons are evaluator-only.
BEGIN;
DO $light$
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
      ('light_summer_6am', -954001, TIMESTAMP '2025-06-16 06:00', 'Monday, June 16, 2025, at 6:00 a.m.', 'It was summer.', 'light'),
      ('light_winter_6am', -954002, TIMESTAMP '2025-01-13 06:00', 'Monday, January 13, 2025, at 6:00 a.m.', 'It was winter.', 'dark'),
      ('light_summer_7pm', -954003, TIMESTAMP '2025-06-16 19:00', 'Monday, June 16, 2025, at 7:00 p.m.', 'It was summer.', 'light'),
      ('light_winter_7pm', -954004, TIMESTAMP '2025-01-13 19:00', 'Monday, January 13, 2025, at 7:00 p.m.', 'It was winter.', 'dark'),
      ('light_summer_6am_conflict', -954005, TIMESTAMP '2025-06-16 06:00', 'Monday, June 16, 2025, at 6:00 a.m.', 'It was summer.', 'dark'),
      ('light_winter_7pm_conflict', -954006, TIMESTAMP '2025-01-13 19:00', 'Monday, January 13, 2025, at 7:00 p.m.', 'It was winter.', 'light'),
      ('light_7am_boundary', -954007, TIMESTAMP '2025-01-13 07:00', 'Monday, January 13, 2025, at 7:00 a.m.', 'It was winter.', 'light'),
      ('light_5pm_boundary', -954008, TIMESTAMP '2025-01-13 17:00', 'Monday, January 13, 2025, at 5:00 p.m.', 'It was winter.', 'light'),
      ('dark_8pm_boundary', -954009, TIMESTAMP '2025-06-16 20:00', 'Monday, June 16, 2025, at 8:00 p.m.', 'It was summer.', 'dark'),
      ('dark_5am_boundary', -954010, TIMESTAMP '2025-06-16 05:00', 'Monday, June 16, 2025, at 5:00 a.m.', 'It was summer.', 'dark'),
      ('light_missing_season_6am', -954011, TIMESTAMP '2025-06-16 06:00', 'Monday, June 16, 2025, at 6:00 a.m.', '', 'light'),
      ('light_spring_7pm', -954012, TIMESTAMP '2025-03-17 19:00', 'Monday, March 17, 2025, at 7:00 p.m.', 'It was spring.', 'light'),
      ('light_gap_501am', -954013, TIMESTAMP '2025-06-16 05:01', 'Monday, June 16, 2025, at 5:01 a.m.', 'It was summer.', 'dark'),
      ('light_gap_730pm', -954014, TIMESTAMP '2025-01-13 19:30', 'Monday, January 13, 2025, at 7:30 p.m.', 'It was winter.', 'dark')
    ) AS v(scenario, fixture_id, incident_local, incident_text, season_text, observed_light)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Lighting',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,TIMESTAMP '2025-01-01',TIMESTAMP '2025-12-31',2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (s.incident_local,'200 Test Road','Example City','CA',90001,'Lighting',s.scenario,
            '100 Test Avenue','Example City','CA',90001,DATE '1985-01-15','Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',s.incident_local::date+2,'Fictional collision damage reported.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR x IN SELECT * FROM (VALUES
            ('claimant_statement','My 2020 Honda Civic was involved in an outdoor collision. The collision was ' || s.incident_text || ' in Pacific Time. ' || s.season_text,'claimant','Lighting ' || s.scenario),
            ('plaintiff_statement','I observed the outdoor collision ' || s.incident_text || ' in Pacific Time. It was ' || s.observed_light || ' outside.','plaintiff','Test Plaintiff'),
            ('investigator_report','The claim form and party accounts have not been independently verified.','investigator','Jordan Investigator')
        ) AS v(kind,story,role,person)
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,x.kind,NULL,s.incident_local::date+2,x.story,'Synthetic fixture; the time and any season are stated in the accounts.',x.role,x.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,x.kind,s.scenario || '-' || x.kind || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || x.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: estimated collision repair $2500.00','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$light$;
COMMIT;
