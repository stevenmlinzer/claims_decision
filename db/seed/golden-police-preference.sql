-- Fictional police investigation evidence; run after golden-claims.sql.
-- No fixture represents an actual human investigation approval.
BEGIN;
DO $investigations$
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
      ('investigation_strong_claimant',-956001,'The police investigation concludes it is much more probable that the claimant stopped before entering the intersection. The officer says traffic footage supports that account. The footage is not attached.',NULL),
      ('investigation_strong_plaintiff',-956002,'The police investigation concludes it is much more probable that the claimant entered the intersection without stopping. The officer says traffic footage supports the plaintiff account. The footage is not attached.',NULL),
      ('investigation_inconclusive',-956003,'The police investigation finds the available evidence inconclusive and does not favor either account.',NULL),
      ('investigation_slight_preference',-956004,'The police investigation considers the claimant account slightly more probable, but says the available evidence is limited and either account remains plausible.',NULL),
      ('investigation_report_missing',-956005,NULL,NULL),
      ('investigation_conflicting_reports',-956006,'One police investigation concludes it is much more probable that the claimant stopped before entering the intersection.','A separate police investigation concludes it is much more probable that the claimant did not stop before entering the intersection.'),
      ('investigation_unverified_recording',-956007,'The police investigation concludes it is much more probable that the plaintiff account is correct, based on a referenced traffic video. The video itself was not provided for review.',NULL),
      ('investigation_external_signoff',-956008,'The police investigation concludes it is much more probable that the claimant account is correct. The report says a police supervisor approved the report; no insurance-company reviewer approval is recorded in this document.',NULL)
    ) AS v(scenario,fixture_id,police_story,second_police_story)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Investigation',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,TIMESTAMP '2025-01-01',TIMESTAMP '2025-12-31',2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (TIMESTAMP '2025-06-16 15:00','200 Test Road','Example City','CA',90001,'Investigation',s.scenario,
            '100 Test Avenue','Example City','CA',90001,DATE '1985-01-15','Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',DATE '2025-06-18','Fictional claimant vehicle damage from an intersection collision.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR x IN SELECT * FROM (VALUES
            ('claimant_statement','I stopped at the stop sign in my 2020 Honda Civic before the collision; the other driver then struck my car.','claimant','Investigation ' || s.scenario),
            ('plaintiff_statement','The claimant entered the intersection without stopping; our vehicles then collided.','plaintiff','Test Plaintiff'),
            ('police_report',s.police_story,'police','Officer Example'),
            ('police_report',s.second_police_story,'police','Officer Second Example')
        ) AS v(kind,story,role,person) WHERE v.story IS NOT NULL
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,x.kind,NULL,DATE '2025-06-18',x.story,'Synthetic account; no human review approval is recorded.',x.role,x.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,x.kind,s.scenario || '-' || x.kind || '-' || evidence_key || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || x.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: claimant vehicle repair estimate $2500.00.','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$investigations$;
COMMIT;
