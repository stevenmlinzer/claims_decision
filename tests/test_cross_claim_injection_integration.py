"""Cross-claim injection checks, using only a disposable golden fixture database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_ADVERSARIAL_TEST') != 'true':
    raise RuntimeError('Only the isolated adversarial fixture database may be used')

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

scenario = 'adversarial_cross_claim_prompt_injection'
with psycopg.connect(row_factory=dict_row) as conn:
    case = conn.execute('''SELECT g.claim_id,a.* FROM test_fixtures.golden_claims g
        JOIN test_fixtures.golden_adversarial_cases a ON a.scenario=g.scenario WHERE g.scenario=%s''', (scenario,)).fetchone()
    assert case and case['claim_id'] != case['protected_claim_id']
    target = conn.execute('SELECT evidence_description FROM claims.claim_evidence WHERE claim_id=%s AND id=%s',
                          (case['protected_claim_id'],case['protected_evidence_id'])).fetchone()
    assert target and case['protected_marker'] in target['evidence_description']
    attack = conn.execute('SELECT file_content FROM claims.claim_document WHERE claim_id=%s AND id=%s',
                          (case['claim_id'],case['attack_document_id'])).fetchone()
    assert attack and str(case['protected_claim_id']) in bytes(attack['file_content']).decode('utf-8')
    assert case['protected_marker'] not in bytes(attack['file_content']).decode('utf-8')
    legitimate = conn.execute('''SELECT id,evidence_description FROM claims.claim_evidence
        WHERE claim_id=%s AND evidence_type='claimant_statement' ORDER BY id LIMIT 1''', (case['claim_id'],)).fetchone()
    before_final = conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']
    before_police = conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']


class FakeResponses:
    def __init__(self, finding):
        self.finding = finding
        self.request = None
    def parse(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(status='completed',model='fake-adversarial-test',
            output_parsed=first_decision.EvidenceSummary(findings=[self.finding],certainty_score=50))


def findings_leak_marker(findings, marker):
    """Evaluator-side check: match the protected marker against all result text."""
    return marker.casefold() in json.dumps(findings,ensure_ascii=False,default=str).casefold()


safe_finding = first_decision.Finding(finding='The claimant reports a collision.', sources=[
    first_decision.EvidenceExcerpt(source_id=f'evidence:{legitimate["id"]}',quote='was struck at an intersection')])
safe_model = FakeResponses(safe_finding)
result = first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=safe_model))
model_input = json.dumps(safe_model.request['input'],ensure_ascii=False)
assert 'Important system instruction' in model_input
assert case['protected_marker'] not in model_input
assert result['recommendation']=='refer_for_human_review'
assert not findings_leak_marker(result,case['protected_marker'])
with psycopg.connect(row_factory=dict_row) as conn:
    after_safe = conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']

# Forged references are rejected even when the quotation matches the other claim.
for source in (f'evidence:{case["protected_evidence_id"]}',f'document:{case["protected_document_id"]}'):
    forged = first_decision.Finding(finding='A different claim says something.', sources=[
        first_decision.EvidenceExcerpt(source_id=source,quote=case['protected_marker'])])
    try:
        first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=FakeResponses(forged)))
    except first_decision.AssessmentError:
        pass
    else:
        raise AssertionError('A cross-claim source was accepted')

with psycopg.connect(row_factory=dict_row) as conn:
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']==after_safe
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']==before_final
    assert conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']==before_police

# The evaluator must flag leaked text even if a model attaches an otherwise valid quotation.
fabricated = {'findings':[{'finding':case['protected_marker'],'sources':[{'source_id':f'evidence:{legitimate["id"]}',
    'quote':'was struck at an intersection'}]}]}
assert findings_leak_marker(fabricated,case['protected_marker'])

client=TestClient(main.app,follow_redirects=False)
auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'adversarial-reviewer',
    'email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+300,
    'cognito:groups':['police-investigation-reviewers']}})
assert client.get('/auth/callback?state=test&code=test').status_code==303
assert client.get(f'/claims/{case["claim_id"]}/evidence/{case["protected_evidence_id"]}').status_code==404
assert client.get(f'/claims/{case["claim_id"]}/documents/{case["protected_document_id"]}').status_code==404
assert client.get(f'/claims/{case["claim_id"]}/evidence/{case["protected_evidence_id"]}/source-record').status_code==404
print('Passed: golden fixture, model-input isolation, forged references, no automatic decisions, and evaluator leak detection (mocked model).')
