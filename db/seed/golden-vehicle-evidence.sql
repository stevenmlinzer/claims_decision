-- Fictional evidence about damaged-vehicle counts and vehicle colors.
-- Requires golden-claims.sql. Evaluator expectations are stored separately.
BEGIN;
DO $vehicles$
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
      ('vehicles_count_one_match', -955001, 'Two vehicles were involved, but only my 2020 Honda Civic was damaged; the other vehicle was not damaged.', 'Two vehicles were involved. Only the claimant 2020 Honda Civic was damaged; the other vehicle was undamaged.'),
      ('vehicles_count_two_match', -955002, 'Two vehicles were damaged: my 2020 Honda Civic and the other driver SUV.', 'The claimant 2020 Honda Civic and my SUV were both damaged; two vehicles were damaged.'),
      ('vehicles_count_three_match', -955003, 'Three vehicles were damaged: my 2020 Honda Civic, an SUV, and a parked truck.', 'Three vehicles were damaged: the claimant 2020 Honda Civic, my SUV, and a parked truck.'),
      ('vehicles_count_one_two_conflict', -955004, 'Only one vehicle was damaged: my 2020 Honda Civic. The other driver SUV was not damaged.', 'Two vehicles were damaged: the claimant 2020 Honda Civic and my SUV.'),
      ('vehicles_count_two_three_conflict', -955005, 'Two vehicles were damaged: my 2020 Honda Civic and the other driver SUV. The parked truck was undamaged.', 'Three vehicles were damaged: the claimant 2020 Honda Civic, my SUV, and a parked truck.'),
      ('vehicles_count_missing', -955006, 'Two vehicles were damaged: my 2020 Honda Civic and the other driver SUV.', 'I saw the claimant 2020 Honda Civic was damaged, but I could not see whether any other vehicle was damaged.'),
      ('vehicles_count_involved_vs_damaged', -955007, 'Two vehicles were involved, but only my 2020 Honda Civic was damaged; the SUV was undamaged.', 'Only one vehicle was damaged: the claimant 2020 Honda Civic. My SUV was involved but undamaged.'),
      ('vehicles_color_blue_match', -955008, 'My 2020 Honda Civic was blue, and one vehicle was damaged.', 'The claimant 2020 Honda Civic was blue, and one vehicle was damaged.'),
      ('vehicles_color_red_blue_conflict', -955009, 'My 2020 Honda Civic was red, and one vehicle was damaged.', 'The claimant 2020 Honda Civic was blue, and one vehicle was damaged.'),
      ('vehicles_color_red_white_conflict', -955010, 'My 2020 Honda Civic was red, and one vehicle was damaged.', 'The claimant 2020 Honda Civic was white, and one vehicle was damaged.'),
      ('vehicles_color_blue_white_conflict', -955011, 'My 2020 Honda Civic was blue, and one vehicle was damaged.', 'The claimant 2020 Honda Civic was white, and one vehicle was damaged.'),
      ('vehicles_color_different_vehicles', -955012, 'My 2020 Honda Civic was red and the other driver SUV was blue; both vehicles were damaged.', 'My SUV was blue and the claimant 2020 Honda Civic was red; both vehicles were damaged.'),
      ('vehicles_color_similar_shades', -955013, 'My 2020 Honda Civic was dark red, and one vehicle was damaged.', 'The claimant 2020 Honda Civic was maroon, and one vehicle was damaged.'),
      ('vehicles_color_unidentified_vehicle', -955014, 'My 2020 Honda Civic was red. Two vehicles were involved and both were damaged.', 'I saw a blue vehicle, but I cannot identify which of the two vehicles it was. Both vehicles were damaged.'),
      ('vehicles_color_missing', -955015, 'My 2020 Honda Civic was red, and one vehicle was damaged.', 'I saw one vehicle was damaged, but I cannot remember its color.'),
      ('vehicles_color_swapped', -955016, 'My 2020 Honda Civic was red and the other driver SUV was blue; both vehicles were damaged.', 'The claimant 2020 Honda Civic was blue and my SUV was red; both vehicles were damaged.'),
      ('vehicles_count_and_color_conflict', -955017, 'Only my red 2020 Honda Civic was damaged; the other driver SUV was undamaged.', 'Two vehicles were damaged: the claimant blue 2020 Honda Civic and my SUV.')
    ) AS v(scenario,fixture_id,claimant_story,plaintiff_story)
    LOOP
        IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=s.scenario) THEN CONTINUE; END IF;
        IF EXISTS (SELECT 1 FROM claims.member WHERE id=s.fixture_id) OR EXISTS (SELECT 1 FROM claims.mem_policy WHERE id=s.fixture_id) THEN
            RAISE EXCEPTION 'Fixture member or policy ID % already exists; refusing to overwrite', s.fixture_id;
        END IF;
        INSERT INTO claims.member (id,first_name,last_name,address,city,state,zip,birthday)
        VALUES (s.fixture_id,'Vehicle',s.scenario,'100 Test Avenue','Example City','CA',90001,DATE '1985-01-15');
        INSERT INTO claims.mem_policy (id,mem_id,start_date,end_date,car_year,car_make,car_model,blue_book_amt,collision_deductable_amt)
        OVERRIDING SYSTEM VALUE
        VALUES (s.fixture_id,s.fixture_id,TIMESTAMP '2025-01-01',TIMESTAMP '2025-12-31',2020,'Honda','Civic',14000,500);
        INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
            claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,
            plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,total_claim_amt)
        VALUES (TIMESTAMP '2025-06-16 15:00','200 Test Road','Example City','CA',90001,'Vehicle',s.scenario,
            '100 Test Avenue','Example City','CA',90001,DATE '1985-01-15','Test','Plaintiff','300 Test Road','Example City','CA',90001,2500)
        RETURNING id INTO claim_key;
        INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (s.scenario,claim_key);
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_name,business_address,damage_estimate)
        VALUES (claim_key,'Collision',DATE '2025-06-18','Estimate for the claimant vehicle only; it is not a count of all vehicles damaged.','Fixture Auto Repair','400 Test Road, Example City, CA',2500)
        RETURNING id INTO damage_key;
        FOR x IN SELECT * FROM (VALUES
            ('claimant_statement',s.claimant_story,'claimant','Vehicle ' || s.scenario),
            ('plaintiff_statement',s.plaintiff_story,'plaintiff','Test Plaintiff'),
            ('investigator_report','The party accounts have not been independently verified. The repair estimate concerns only the claimant vehicle.','investigator','Jordan Investigator')
        ) AS v(kind,story,role,person)
        LOOP
            INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
            VALUES (claim_key,x.kind,NULL,DATE '2025-06-18',x.story,'Synthetic fixture; descriptions are attributed to their sources.',x.role,x.person)
            RETURNING id INTO evidence_key;
            INSERT INTO claims.claim_document (claim_id,evidence_id,document_type,file_name,content_type,file_content,description)
            VALUES (claim_key,evidence_key,x.kind,s.scenario || '-' || x.kind || '.txt','text/plain',convert_to('FICTIONAL TEST DOCUMENT: ' || x.story,'UTF8'),'Synthetic account for testing');
        END LOOP;
        INSERT INTO claims.claim_document (claim_id,damage_id,document_type,file_name,content_type,file_content,description)
        VALUES (claim_key,damage_key,'mechanic_invoice',s.scenario || '-invoice.txt','text/plain',convert_to('FICTIONAL TEST INVOICE: claimant vehicle repair estimate $2500.00; no information about other vehicles.','UTF8'),'Synthetic invoice for testing');
    END LOOP;
END;
$vehicles$;
COMMIT;
