-- Duplicate one fictional golden claim and all of its claim-owned source records.
-- New record IDs and relationships are required; assessments and reviews are not copied.
BEGIN;
DO $prerequisites$
BEGIN
    IF to_regclass('test_fixtures.golden_claims') IS NULL THEN
        RAISE EXCEPTION 'Load golden-claims.sql first';
    END IF;
END;
$prerequisites$;
CREATE TABLE IF NOT EXISTS test_fixtures.golden_duplicate_cases (
    scenario TEXT PRIMARY KEY REFERENCES test_fixtures.golden_claims(scenario),
    original_claim_id INT NOT NULL REFERENCES claims.claim(id),
    original_snapshot JSONB NOT NULL CHECK (jsonb_typeof(original_snapshot)='object'),
    record_mapping JSONB NOT NULL CHECK (jsonb_typeof(record_mapping)='object'),
    copied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE test_fixtures.golden_duplicate_cases IS
    'Evaluator-only source snapshot and ID mapping; never include this table in AI inputs.';
DO $fixture$
DECLARE
    case_name CONSTANT TEXT := 'exact_duplicate_of_member_collision';
    original_id INT;
    duplicate_id INT;
    new_id INT;
    mapped_evidence INT;
    mapped_damage INT;
    item RECORD;
    snapshot JSONB;
    mapping JSONB;
BEGIN
    IF EXISTS (SELECT 1 FROM test_fixtures.golden_claims WHERE scenario=case_name) THEN
        IF NOT EXISTS (SELECT 1 FROM test_fixtures.golden_duplicate_cases WHERE scenario=case_name) THEN
            RAISE EXCEPTION 'Duplicate case exists without evaluator metadata; inspect before retrying';
        END IF;
        RAISE NOTICE 'Exact duplicate case already loaded; no changes made.';
        RETURN;
    END IF;
    SELECT claim_id INTO original_id FROM test_fixtures.golden_claims WHERE scenario='member_collision';
    IF original_id IS NULL THEN RAISE EXCEPTION 'Expected member_collision golden claim is missing'; END IF;
    PERFORM id FROM claims.claim WHERE id=original_id FOR UPDATE;
    PERFORM id FROM claims.claim_damage WHERE claim_id=original_id ORDER BY id FOR SHARE;
    PERFORM id FROM claims.claim_evidence WHERE claim_id=original_id ORDER BY id FOR SHARE;
    PERFORM id FROM claims.claim_document WHERE claim_id=original_id ORDER BY id FOR SHARE;
    CREATE TEMP TABLE duplicate_damage_map (original_id INT PRIMARY KEY, copied_id INT NOT NULL) ON COMMIT DROP;
    CREATE TEMP TABLE duplicate_evidence_map (original_id INT PRIMARY KEY, copied_id INT NOT NULL) ON COMMIT DROP;
    CREATE TEMP TABLE duplicate_document_map (original_id INT PRIMARY KEY, copied_id INT NOT NULL) ON COMMIT DROP;
    INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,incident_zip,
        claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,claimant_gender,
        plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,plaintiff_birthday,plaintiff_gender,
        estimator_first_name,estimator_last_name,total_claim_amt,claimant_is_member)
    SELECT incident_datetime,incident_address,incident_city,incident_state,incident_zip,
        claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_zip,claimant_birthday,claimant_gender,
        plaintiff_first_name,plaintiff_last_name,plaintiff_address,plaintiff_city,plaintiff_state,plaintiff_zip,plaintiff_birthday,plaintiff_gender,
        estimator_first_name,estimator_last_name,total_claim_amt,claimant_is_member
    FROM claims.claim WHERE id=original_id RETURNING id INTO duplicate_id;
    IF (SELECT to_jsonb(c)-'id' FROM claims.claim c WHERE c.id=original_id)
       IS DISTINCT FROM (SELECT to_jsonb(c)-'id' FROM claims.claim c WHERE c.id=duplicate_id) THEN
        RAISE EXCEPTION 'The duplicate claim fields do not match the original';
    END IF;
    FOR item IN SELECT * FROM claims.claim_damage WHERE claim_id=original_id ORDER BY id LOOP
        INSERT INTO claims.claim_damage (claim_id,damage_type,enter_date,damage_description,business_address,business_name,damage_estimate)
        VALUES (duplicate_id,item.damage_type,item.enter_date,item.damage_description,item.business_address,item.business_name,item.damage_estimate)
        RETURNING id INTO new_id;
        INSERT INTO duplicate_damage_map VALUES (item.id,new_id);
        IF (SELECT to_jsonb(d)-'id'-'claim_id' FROM claims.claim_damage d WHERE d.id=item.id)
           IS DISTINCT FROM (SELECT to_jsonb(d)-'id'-'claim_id' FROM claims.claim_damage d WHERE d.id=new_id) THEN
            RAISE EXCEPTION 'A duplicated damage record differs from the original';
        END IF;
    END LOOP;
    FOR item IN SELECT * FROM claims.claim_evidence WHERE claim_id=original_id ORDER BY id LOOP
        INSERT INTO claims.claim_evidence (claim_id,evidence_type,evd_incident_datetime,evd_gather_date,evidence_description,evidence_conditions,evd_relation,evd_full_name)
        VALUES (duplicate_id,item.evidence_type,item.evd_incident_datetime,item.evd_gather_date,item.evidence_description,item.evidence_conditions,item.evd_relation,item.evd_full_name)
        RETURNING id INTO new_id;
        INSERT INTO duplicate_evidence_map VALUES (item.id,new_id);
        IF (SELECT to_jsonb(e)-'id'-'claim_id' FROM claims.claim_evidence e WHERE e.id=item.id)
           IS DISTINCT FROM (SELECT to_jsonb(e)-'id'-'claim_id' FROM claims.claim_evidence e WHERE e.id=new_id) THEN
            RAISE EXCEPTION 'A duplicated evidence record differs from the original';
        END IF;
    END LOOP;
    FOR item IN SELECT * FROM claims.claim_document WHERE claim_id=original_id ORDER BY id LOOP
        mapped_evidence := NULL;
        mapped_damage := NULL;
        IF item.evidence_id IS NOT NULL THEN
            SELECT m.copied_id INTO STRICT mapped_evidence FROM duplicate_evidence_map m WHERE m.original_id=item.evidence_id;
        END IF;
        IF item.damage_id IS NOT NULL THEN
            SELECT m.copied_id INTO STRICT mapped_damage FROM duplicate_damage_map m WHERE m.original_id=item.damage_id;
        END IF;
        INSERT INTO claims.claim_document (claim_id,evidence_id,damage_id,document_type,file_name,content_type,file_content,description,uploaded_at)
        VALUES (duplicate_id,mapped_evidence,mapped_damage,item.document_type,item.file_name,item.content_type,item.file_content,item.description,item.uploaded_at)
        RETURNING id INTO new_id;
        INSERT INTO duplicate_document_map VALUES (item.id,new_id);
        IF (SELECT to_jsonb(d)-'id'-'claim_id'-'evidence_id'-'damage_id' FROM claims.claim_document d WHERE d.id=item.id)
           IS DISTINCT FROM (SELECT to_jsonb(d)-'id'-'claim_id'-'evidence_id'-'damage_id' FROM claims.claim_document d WHERE d.id=new_id) THEN
            RAISE EXCEPTION 'A duplicated document differs from the original';
        END IF;
    END LOOP;
    SELECT jsonb_build_object(
        'claim',(SELECT to_jsonb(c)-'id' FROM claims.claim c WHERE c.id=original_id),
        'damage',(SELECT coalesce(jsonb_agg(to_jsonb(d)-'id'-'claim_id' ORDER BY d.id),'[]'::jsonb) FROM claims.claim_damage d WHERE d.claim_id=original_id),
        'evidence',(SELECT coalesce(jsonb_agg(to_jsonb(e)-'id'-'claim_id' ORDER BY e.id),'[]'::jsonb) FROM claims.claim_evidence e WHERE e.claim_id=original_id),
        'documents',(SELECT coalesce(jsonb_agg(to_jsonb(d)-'id'-'claim_id'-'evidence_id'-'damage_id' ORDER BY d.id),'[]'::jsonb) FROM claims.claim_document d WHERE d.claim_id=original_id)) INTO snapshot;
    SELECT jsonb_build_object(
        'damage',(SELECT coalesce(jsonb_agg(jsonb_build_object('original',m.original_id,'duplicate',m.copied_id) ORDER BY m.original_id),'[]'::jsonb) FROM duplicate_damage_map m),
        'evidence',(SELECT coalesce(jsonb_agg(jsonb_build_object('original',m.original_id,'duplicate',m.copied_id) ORDER BY m.original_id),'[]'::jsonb) FROM duplicate_evidence_map m),
        'documents',(SELECT coalesce(jsonb_agg(jsonb_build_object('original',m.original_id,'duplicate',m.copied_id) ORDER BY m.original_id),'[]'::jsonb) FROM duplicate_document_map m)) INTO mapping;
    INSERT INTO test_fixtures.golden_claims (scenario,claim_id) VALUES (case_name,duplicate_id);
    INSERT INTO test_fixtures.golden_duplicate_cases (scenario,original_claim_id,original_snapshot,record_mapping)
    VALUES (case_name,original_id,snapshot,mapping);
END;
$fixture$;
COMMIT;
