"""Exact-duplicate fixture checks against a disposable golden database only."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_DUPLICATE_TEST') != 'true':
    raise RuntimeError('Only the isolated duplicate fixture database may be used')

import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import auth
import first_decision
import main


def without(row,*keys):
    return {k:v for k,v in row.items() if k not in keys}


def source_snapshot(conn,claim_id):
    result={'claim':conn.execute('SELECT * FROM claims.claim WHERE id=%s',(claim_id,)).fetchone()}
    for key,table in [('damage','claims.claim_damage'),('evidence','claims.claim_evidence'),('documents','claims.claim_document')]:
        result[key]=conn.execute(f'SELECT * FROM {table} WHERE claim_id=%s ORDER BY id',(claim_id,)).fetchall()
    return json.dumps(result,sort_keys=True,default=str,ensure_ascii=False)


scenario='exact_duplicate_of_member_collision'
with psycopg.connect(row_factory=dict_row) as conn:
    fixture=conn.execute('''SELECT g.claim_id,d.* FROM test_fixtures.golden_claims g
        JOIN test_fixtures.golden_duplicate_cases d ON d.scenario=g.scenario WHERE g.scenario=%s''',(scenario,)).fetchone()
    assert fixture
    duplicate,original=fixture['claim_id'],fixture['original_claim_id']
    assert duplicate!=original
    original_row=conn.execute('SELECT * FROM claims.claim WHERE id=%s',(original,)).fetchone()
    duplicate_row=conn.execute('SELECT * FROM claims.claim WHERE id=%s',(duplicate,)).fetchone()
    assert without(original_row,'id')==without(duplicate_row,'id')
    mappings=fixture['record_mapping']
    maps={kind:{entry['original']:entry['duplicate'] for entry in mappings[kind]} for kind in ('damage','evidence','documents')}
    for kind,table in [('damage','claims.claim_damage'),('evidence','claims.claim_evidence'),('documents','claims.claim_document')]:
        original_rows=conn.execute(f'SELECT * FROM {table} WHERE claim_id=%s ORDER BY id',(original,)).fetchall()
        duplicate_rows=conn.execute(f'SELECT * FROM {table} WHERE claim_id=%s ORDER BY id',(duplicate,)).fetchall()
        assert len(original_rows)==len(duplicate_rows)==len(maps[kind])
        duplicate_by_id={row['id']:row for row in duplicate_rows}
        for row in original_rows:
            copied=duplicate_by_id[maps[kind][row['id']]]
            assert row['id'] != copied['id']
            if kind=='documents':
                assert without(row,'id','claim_id','evidence_id','damage_id')==without(copied,'id','claim_id','evidence_id','damage_id')
                assert copied['evidence_id']==(maps['evidence'][row['evidence_id']] if row['evidence_id'] is not None else None)
                assert copied['damage_id']==(maps['damage'][row['damage_id']] if row['damage_id'] is not None else None)
            else:
                assert without(row,'id','claim_id')==without(copied,'id','claim_id')
    for table in ('claim_assessment','claim_final_decision','police_investigation_review','claim_review_queue_event','claim_policy_confirmation'):
        assert conn.execute(f'SELECT count(*) AS n FROM claims.{table} WHERE claim_id=%s',(duplicate,)).fetchone()['n']==0
    captured=conn.execute('''SELECT jsonb_build_object(
        'claim',(SELECT to_jsonb(c)-'id' FROM claims.claim c WHERE c.id=%s),
        'damage',(SELECT coalesce(jsonb_agg(to_jsonb(d)-'id'-'claim_id' ORDER BY d.id),'[]'::jsonb) FROM claims.claim_damage d WHERE d.claim_id=%s),
        'evidence',(SELECT coalesce(jsonb_agg(to_jsonb(e)-'id'-'claim_id' ORDER BY e.id),'[]'::jsonb) FROM claims.claim_evidence e WHERE e.claim_id=%s),
        'documents',(SELECT coalesce(jsonb_agg(to_jsonb(d)-'id'-'claim_id'-'evidence_id'-'damage_id' ORDER BY d.id),'[]'::jsonb) FROM claims.claim_document d WHERE d.claim_id=%s)) AS value''',(original,original,original,original)).fetchone()['value']
    assert captured==fixture['original_snapshot']
    evidence=conn.execute("SELECT id,evidence_description FROM claims.claim_evidence WHERE claim_id=%s AND evidence_type='police_report' ORDER BY id LIMIT 1",(duplicate,)).fetchone()
    assert evidence
    before_original=source_snapshot(conn,original)


class FakeResponses:
    def __init__(self): self.request=None
    def parse(self,**kwargs):
        self.request=kwargs
        return SimpleNamespace(status='completed',model='fake-duplicate-test',output_parsed=first_decision.EvidenceSummary(
            findings=[first_decision.Finding(finding='The police report describes a collision.',sources=[
                first_decision.EvidenceExcerpt(source_id=f'evidence:{evidence["id"]}',quote=evidence['evidence_description'])])],certainty_score=50))

fake=FakeResponses()
result=first_decision.assess_claim(duplicate,client=SimpleNamespace(responses=fake))
assert result['claim_id']==duplicate and result['recommendation']=='refer_for_human_review'
assert scenario not in json.dumps(fake.request['input'],ensure_ascii=False)
with psycopg.connect(row_factory=dict_row) as conn:
    assert source_snapshot(conn,original)==before_original
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(duplicate,)).fetchone()['n']==0

client=TestClient(main.app,follow_redirects=False)
auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'duplicate-reviewer',
    'email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+300,
    'cognito:groups':['police-investigation-reviewers']}})
assert client.get('/auth/callback?state=test&code=test').status_code==303
for item in mappings['documents']:
    assert client.get(f'/claims/{duplicate}/documents/{item["duplicate"]}').status_code==200
    assert client.get(f'/claims/{duplicate}/documents/{item["original"]}').status_code==404
print('Passed: exact claim and source copies, independent IDs and histories, correct document links, and source preservation (mocked model).')
