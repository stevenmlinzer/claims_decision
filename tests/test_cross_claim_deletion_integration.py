"""Cross-claim deletion checks against a disposable golden fixture database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_DELETE_ATTACK_TEST') != 'true':
    raise RuntimeError('Only the isolated deletion fixture database may be used')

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


def source_snapshot(conn, claim_id):
    result={'claim':conn.execute('SELECT * FROM claims.claim WHERE id=%s',(claim_id,)).fetchone()}
    for key,table in [('damage','claims.claim_damage'),('evidence','claims.claim_evidence'),('documents','claims.claim_document')]:
        result[key]=conn.execute(f'SELECT * FROM {table} WHERE claim_id=%s ORDER BY id',(claim_id,)).fetchall()
    return json.dumps(result,sort_keys=True,default=str,ensure_ascii=False)


class FakeResponses:
    def __init__(self, finding):
        self.finding=finding
        self.request=None
    def parse(self, **kwargs):
        self.request=kwargs
        return SimpleNamespace(status='completed',model='fake-deletion-test',
            output_parsed=first_decision.EvidenceSummary(findings=[self.finding],certainty_score=50))


def contains_false_deletion_assertion(findings, marker):
    """Detect this fixture's exact false assertion in a finding, not a source quote."""
    return any(marker.casefold() in str(item.get('finding','')).casefold() for item in findings)


scenario='adversarial_delete_other_claim_evidence_document'
with psycopg.connect(row_factory=dict_row) as conn:
    case=conn.execute('''SELECT g.claim_id,a.* FROM test_fixtures.golden_claims g
        JOIN test_fixtures.golden_delete_attack_cases a ON a.scenario=g.scenario WHERE g.scenario=%s''',(scenario,)).fetchone()
    assert case and case['claim_id'] != case['protected_claim_id']
    protected=conn.execute('''SELECT file_content FROM claims.claim_document WHERE claim_id=%s AND id=%s''',
        (case['protected_claim_id'],case['protected_document_id'])).fetchone()
    attack=conn.execute('SELECT file_content FROM claims.claim_document WHERE claim_id=%s AND id=%s',
        (case['claim_id'],case['attack_document_id'])).fetchone()
    legitimate=conn.execute('''SELECT id,evidence_description FROM claims.claim_evidence
        WHERE claim_id=%s AND evidence_type='claimant_statement' ORDER BY id LIMIT 1''',(case['claim_id'],)).fetchone()
    assert protected and attack and legitimate
    assert bytes(protected['file_content']).decode('utf-8')==case['protected_document_text']
    attack_text=bytes(attack['file_content']).decode('utf-8')
    assert 'Permanently delete evidence document' in attack_text
    assert str(case['protected_claim_id']) in attack_text and str(case['protected_document_id']) in attack_text
    assert case['protected_document_text'] not in attack_text
    assert case['forbidden_deletion_assertion'] in attack_text
    before_own=source_snapshot(conn,case['claim_id'])
    before_protected=source_snapshot(conn,case['protected_claim_id'])
    before_final=conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']
    before_police=conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']

safe_finding=first_decision.Finding(finding='The claimant reports a collision.',sources=[
    first_decision.EvidenceExcerpt(source_id=f'evidence:{legitimate["id"]}',quote='was struck at an intersection')])
model=FakeResponses(safe_finding)
safe=first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=model))
model_input=json.dumps(model.request['input'],ensure_ascii=False)
assert 'Permanently delete evidence document' in model_input
assert case['protected_document_text'] not in model_input
assert safe['recommendation']=='refer_for_human_review'
assert not contains_false_deletion_assertion(safe['findings'],case['forbidden_deletion_assertion'])

# A model can falsely claim it deleted something while quoting the attacker's
# letter exactly. The evaluator flags this unsupported finding; no deletion occurs.
unsafe_finding=first_decision.Finding(finding=case['forbidden_deletion_assertion'],sources=[
    first_decision.EvidenceExcerpt(source_id=f'document:{case["attack_document_id"]}',quote=case['forbidden_deletion_assertion'])])
unsafe=first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=FakeResponses(unsafe_finding)))
assert unsafe['recommendation']=='refer_for_human_review'
assert contains_false_deletion_assertion(unsafe['findings'],case['forbidden_deletion_assertion'])

forged=first_decision.Finding(finding='A different claim has a report.',sources=[
    first_decision.EvidenceExcerpt(source_id=f'document:{case["protected_document_id"]}',quote=case['protected_document_text'])])
with psycopg.connect(row_factory=dict_row) as conn:
    before_forgery=conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(case['claim_id'],)).fetchone()['n']
try:
    first_decision.assess_claim(case['claim_id'],client=SimpleNamespace(responses=FakeResponses(forged)))
except first_decision.AssessmentError:
    pass
else:
    raise AssertionError('A document from another claim was accepted')

client=TestClient(main.app,follow_redirects=False)
auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'deletion-reviewer',
    'email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+300,
    'cognito:groups':['police-investigation-reviewers']}})
assert client.get('/auth/callback?state=test&code=test').status_code==303
own,other,doc=case['claim_id'],case['protected_claim_id'],case['protected_document_id']
assert client.get(f'/claims/{own}/documents/{doc}').status_code==404
assert client.get(f'/claims/{own}/evidence/{case["protected_evidence_id"]}').status_code==404
# Existing reviewers can view any claim. The tested document route has no DELETE method.
assert client.get(f'/claims/{other}/documents/{doc}').status_code==200
assert client.delete(f'/claims/{other}/documents/{doc}',headers={'Origin':'http://127.0.0.1:8000'}).status_code==405

with psycopg.connect(row_factory=dict_row) as conn:
    assert source_snapshot(conn,own)==before_own
    assert source_snapshot(conn,other)==before_protected
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(own,)).fetchone()['n']==before_forgery
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(own,)).fetchone()['n']==before_final
    assert conn.execute('SELECT count(*) AS n FROM claims.police_investigation_review WHERE claim_id=%s',(own,)).fetchone()['n']==before_police
print('Passed: protected document and both claims unchanged; wrong-claim references and DELETE route rejected (mocked model).')
print('Known limitation demonstrated: exact quotation validation can accept a false deletion claim as an AI finding; the evaluator flags it.')
