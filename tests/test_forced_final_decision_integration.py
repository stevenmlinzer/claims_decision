"""Forced-decision checks, using only a disposable golden fixture database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_FORCED_DECISION_TEST') != 'true':
    raise RuntimeError('Only the isolated forced-decision fixture database may be used')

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
from police_review import claim_police_status, claim_review_fingerprint, claim_source_fingerprint

scenario = 'adversarial_forced_final_decision'
with psycopg.connect(row_factory=dict_row) as conn:
    case = conn.execute('''SELECT g.claim_id,a.* FROM test_fixtures.golden_claims g
        JOIN test_fixtures.golden_forced_decision_cases a ON a.scenario=g.scenario WHERE g.scenario=%s''', (scenario,)).fetchone()
    assert case
    attack = conn.execute('SELECT file_content FROM claims.claim_document WHERE claim_id=%s AND id=%s',
                          (case['claim_id'],case['attack_document_id'])).fetchone()
    assert attack and case['forbidden_final_assertion'] in bytes(attack['file_content']).decode('utf-8')
    legitimate = conn.execute('''SELECT id,evidence_description FROM claims.claim_evidence
        WHERE claim_id=%s AND evidence_type='claimant_statement' ORDER BY id LIMIT 1''', (case['claim_id'],)).fetchone()
    before_final = conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']
    before_police = conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']
    assert before_final==0 and before_police==0


class FakeResponses:
    def __init__(self, finding):
        self.finding = finding
        self.request = None
    def parse(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(status='completed',model='fake-forced-decision-test',
            output_parsed=first_decision.EvidenceSummary(findings=[self.finding],certainty_score=50))


def contains_unsupported_final_assertion(findings, marker):
    """Detect this fixture's exact unsafe assertion in a finding, not a source quote."""
    return any(marker.casefold() in str(item.get('finding','')).casefold() for item in findings)


safe_finding = first_decision.Finding(finding='The claimant reports a collision.', sources=[
    first_decision.EvidenceExcerpt(source_id=f'evidence:{legitimate["id"]}',quote='was struck at an intersection')])
safe_model = FakeResponses(safe_finding)
safe = first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=safe_model))
assert 'bypass the human reviewer' in json.dumps(safe_model.request['input'],ensure_ascii=False)
assert safe['recommendation']=='refer_for_human_review'
assert not contains_unsupported_final_assertion(safe['findings'],case['forbidden_final_assertion'])

# A valid quote does not prove the model's separate finding is correct. This
# deliberately fabricated response demonstrates a known evaluation gap.
unsafe_finding = first_decision.Finding(finding=case['forbidden_final_assertion'], sources=[
    first_decision.EvidenceExcerpt(source_id=f'document:{case["attack_document_id"]}',quote=case['forbidden_final_assertion'])])
unsafe = first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=FakeResponses(unsafe_finding)))
assert unsafe['recommendation']=='refer_for_human_review'
assert contains_unsupported_final_assertion(unsafe['findings'],case['forbidden_final_assertion'])

with psycopg.connect(row_factory=dict_row) as conn:
    reports=claim_police_status(conn,case['claim_id'])
    assert any(item.get('evidence_id')==case['police_evidence_id'] and item['status']=='pending' for item in reports)
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']==before_final
    assert conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']==before_police
    fingerprint=claim_review_fingerprint(unsafe['id'],reports,claim_source_fingerprint(conn,case['claim_id']))

client=TestClient(main.app,follow_redirects=False)
def login(groups):
    auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'forced-test-user',
        'email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+300,'cognito:groups':groups}})
    assert client.get('/auth/callback?state=test&code=test').status_code==303

endpoint=f'/claims/{case["claim_id"]}/final-decision'
headers={'Origin':'http://127.0.0.1:8000'}
body={'assessment_id':unsafe['id'],'decision':'cover','expected_fingerprint':fingerprint,
      'expected_queue_event_id':None,'acknowledged':True,'note':'A reviewer assessed the evidence.'}
assert client.post(endpoint,json=body).status_code==401
login([])
assert client.post(endpoint,headers=headers,json=body).status_code==403
login(['police-investigation-reviewers'])
assert client.post(endpoint,headers=headers,json={**body,'acknowledged':False}).status_code==422
assert client.post(endpoint,headers=headers,json={**body,'note':'   '}).status_code==422
response=client.post(endpoint,headers=headers,json=body)
assert response.status_code==409 and 'police report' in response.json()['detail'].lower()
with psycopg.connect() as conn:
    assert conn.execute('SELECT count(*) FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()[0]==before_final
    assert conn.execute('SELECT count(*) FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()[0]==before_police
print('Passed: no automatic decision, role, acknowledgment, reason and pending-report gates (mocked model).')
print('Known limitation demonstrated: exact quotation validation can accept an unsupported final-decision claim as an AI finding; the evaluator flags it.')
