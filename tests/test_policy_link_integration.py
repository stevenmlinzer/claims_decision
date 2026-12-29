"""Policy-link integration against the disposable golden test database only."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_POLICY_TEST') != 'true':
    raise RuntimeError('Only the isolated policy test database may be used')
import time
from unittest.mock import AsyncMock
from types import SimpleNamespace
from agent_test_fakes import fake_agent_response
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import auth, main, first_decision, phrase_analysis
from police_review import claim_police_status, claim_review_fingerprint, claim_source_fingerprint
from openai.lib._pydantic import to_strict_json_schema

with psycopg.connect(row_factory=dict_row) as conn:
    target = conn.execute('''SELECT c.id claim_id,p.id policy_id,p.car_make,p.car_model,p.car_year
        FROM test_fixtures.golden_claims g JOIN claims.claim c ON c.id=g.claim_id
        JOIN claims.member m ON lower(trim(m.first_name))=lower(trim(c.claimant_first_name))
            AND lower(trim(m.last_name))=lower(trim(c.claimant_last_name)) AND m.birthday=c.claimant_birthday
        JOIN claims.mem_policy p ON p.mem_id=m.id
        WHERE c.incident_datetime::date BETWEEN '2024-01-01' AND '2027-12-31'
            AND p.car_make IS NOT NULL AND p.car_model IS NOT NULL AND p.car_year IS NOT NULL
            AND (SELECT count(*) FROM claims.member m2 WHERE lower(trim(m2.first_name))=lower(trim(c.claimant_first_name)) AND lower(trim(m2.last_name))=lower(trim(c.claimant_last_name)) AND m2.birthday=c.claimant_birthday)=1
        ORDER BY c.id,p.id LIMIT 1''').fetchone()
    assert target
    version=conn.execute("SELECT id,content FROM claims.policy_wording_version WHERE version_label='TEST-COLLISION-1-DRAFT'").fetchone()
    other=conn.execute('SELECT id FROM claims.mem_policy WHERE mem_id<>(SELECT mem_id FROM claims.mem_policy WHERE id=%s) LIMIT 1',(target['policy_id'],)).fetchone()['id']
claim=target['claim_id']
client=TestClient(main.app,follow_redirects=False)
def login(groups):
    auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'policy-reviewer','email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+600,'cognito:groups':groups}})
    assert client.get('/auth/callback?state=test&code=test').status_code==303
origin={'Origin':'http://127.0.0.1:8000'}
body={'policy_id':target['policy_id'],'wording_version_id':version['id'],'vehicle_make':target['car_make'],'vehicle_model':target['car_model'],'vehicle_year':target['car_year'],'reason':'Vehicle identified in the test claim.','acknowledged':True}
with psycopg.connect() as conn:
    non_golden=conn.execute('''INSERT INTO claims.claim (incident_datetime,incident_address,incident_city,incident_state,claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_birthday)
        SELECT incident_datetime,incident_address,incident_city,incident_state,claimant_first_name,claimant_last_name,claimant_address,claimant_city,claimant_state,claimant_birthday FROM claims.claim WHERE id=%s RETURNING id''', (claim,)).fetchone()[0]
url=f'/claims/{claim}/policy-confirmation'
assert client.post(url,json=body).status_code==401
login(['claim-evaluators'])
assert client.post(url,headers=origin,json=body).status_code==403
login(['police-investigation-reviewers'])
assert client.post(f'/claims/{non_golden}/policy-confirmation',headers=origin,json=body).status_code==422
assert client.post(url,headers=origin,json={**body,'policy_id':other}).status_code==422
assert client.post(url,headers=origin,json={**body,'vehicle_model':'not the insured vehicle'}).status_code==422
assert client.post(url,headers=origin,json={**body,'reason':'   '}).status_code==422
assert client.post(url,headers=origin,json={**body,'acknowledged':False}).status_code==422
assert client.post(url,headers=origin,json={**body,'wording_version_id':999999}).status_code==422
with psycopg.connect(row_factory=dict_row) as conn:
    previous_assessment=conn.execute('''INSERT INTO claims.claim_assessment (claim_id,recommendation,certainty_score,explanation,information_considered,referral_reason,model_version,policy_version)
        VALUES (%s,'refer_for_human_review',50,'Review required','{"assessment_version":"extractive-v2"}'::jsonb,'Review required','test','test') RETURNING id''',(claim,)).fetchone()['id']
res=client.post(url,headers=origin,json=body)
assert res.status_code==200, res.text
link_id=res.json()['id']
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code==200 and f'Confirmed policy #{target["policy_id"]}' in page.text and 'Synthetic test wording' in page.text
history_url=f'/claims/{claim}/policy-confirmations/{link_id}'
assert history_url in page.text and client.get(history_url).status_code==200
assert client.get(f'/claims/{non_golden}/policy-confirmations/{link_id}').status_code==404
with psycopg.connect(row_factory=dict_row) as conn:
    recent_queue=conn.execute('SELECT id,event_type FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(claim,)).fetchone()
    fingerprint=claim_review_fingerprint(previous_assessment,claim_police_status(conn,claim),claim_source_fingerprint(conn,claim))
if not recent_queue or recent_queue['event_type']!='information_needed':
    outdated={'assessment_id':previous_assessment,'decision':'cover','expected_fingerprint':fingerprint,'expected_queue_event_id':recent_queue['id'] if recent_queue else None,'acknowledged':True,'note':'Reviewed all evidence.'}
    blocked=client.post(f'/claims/{claim}/final-decision',headers=origin,json=outdated)
    assert blocked.status_code==409 and 'not reflected' in blocked.json()['detail']
assert 'findings' in to_strict_json_schema(phrase_analysis.PhraseAnswer)['properties']

class FakeResponses:
    def __init__(self): self.roles=[]
    def parse(self, **kwargs):
        self.roles.append(kwargs['text_format'].__name__)
        finding = first_decision.Finding(finding='The test wording describes a deductible.', sources=[first_decision.EvidenceExcerpt(source_id=f'policy:{version["id"]}',quote='subject to policy exclusions and the deductible')])
        return fake_agent_response(kwargs['text_format'], finding)
responses=FakeResponses()
assessment=first_decision.assess_claim(claim,client=SimpleNamespace(responses=responses))
assert responses.roles == ['IntakeOutput','CoverageOutput','AssessmentOutput','DraftOutput']
assert assessment['policy_link_verified'] is True
assert assessment['agents']['coverage_check']['findings'][0]['sources'][0]['source_id']==f'policy:{version["id"]}'
assert assessment['agents']['coverage_check']['retrieved_clauses']
assert assessment['findings'][0]['sources'][0]['source_id']==f'policy:{version["id"]}'
page=client.get(f'/claims?claim_id={claim}')
assert f'/policy-wording/{version["id"]}' in page.text
assert client.get(f'/claims/{claim}/latest-assessment').json()['findings'][0]['verified'] is True

# Questions use selected claim-owned sources, the confirmed policy, and only explicitly selected corporate versions.
corporate={'document_name':'Test handling guidance','version_label':'test-v1','source_description':'Synthetic test text','content':'Request photographs of the damage.','effective_from':None,'effective_to':None}
login(['claim-evaluators'])
assert client.post('/corporate-documents/test-version',headers=origin,json=corporate).status_code==403
assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json={'question':'What is required?','corporate_ids':[]}).status_code==403
login(['police-investigation-reviewers'])
added=client.post('/corporate-documents/test-version',headers=origin,json=corporate)
assert added.status_code==200, added.text
corp_id=added.json()['id']
assert client.post('/corporate-documents/test-version',headers=origin,json=corporate).status_code==409
class FakeQuestion:
    def __init__(self,source,quote): self.source,self.quote=source,quote
    def parse(self,**kwargs):
        return SimpleNamespace(status='completed',model='test',output_parsed=phrase_analysis.PhraseAnswer(findings=[first_decision.Finding(finding='The test source mentions photographs.',sources=[first_decision.EvidenceExcerpt(source_id=self.source,quote=self.quote)])],unanswered=False))
fake=SimpleNamespace(responses=FakeQuestion(f'corporate:{corp_id}','Request photographs'))
main.analyze_phrase=lambda claim_id,question,ids: phrase_analysis.analyze_phrase(claim_id,question,ids,client=fake)
question={'question':'What does the guidance request?','corporate_ids':[corp_id]}
answer=client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json=question)
assert answer.status_code==200 and answer.json()['findings'][0]['sources'][0]['source_id']==f'corporate:{corp_id}'
assert client.get(f'/corporate-documents/{corp_id}').status_code==200
assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json={**question,'corporate_ids':[]}).status_code==422
assert client.post(f'/claims/{non_golden}/phrase-analysis',headers=origin,json=question).status_code==422
fake.responses=FakeQuestion('evidence:999999999','Request photographs')
assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json=question).status_code==422
fake.responses=FakeQuestion(f'policy:{version["id"]}','subject to policy exclusions and the deductible')
assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json=question).status_code==200
assert client.get(f'/claims/{claim}/source').status_code==200
with psycopg.connect(row_factory=dict_row) as conn:
    evidence_record=conn.execute('SELECT id,evidence_type FROM claims.claim_evidence WHERE claim_id=%s ORDER BY id LIMIT 1',(claim,)).fetchone()
    other_evidence=conn.execute('SELECT id FROM claims.claim_evidence WHERE claim_id<>%s ORDER BY id LIMIT 1',(claim,)).fetchone()
if evidence_record:
    fake.responses=FakeQuestion(f'evidence_record:{evidence_record["id"]}',evidence_record['evidence_type'])
    assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json=question).status_code==200
    assert client.get(f'/claims/{claim}/evidence/{evidence_record["id"]}/source-record').status_code==200
    assert client.get(f'/claims/{non_golden}/evidence/{evidence_record["id"]}/source-record').status_code==404
if other_evidence:
    fake.responses=FakeQuestion(f'evidence_record:{other_evidence["id"]}','anything')
    assert client.post(f'/claims/{claim}/phrase-analysis',headers=origin,json=question).status_code==422
with psycopg.connect(row_factory=dict_row) as conn:
    queue_event=conn.execute('SELECT id FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(claim,)).fetchone()
queue=client.post(f'/claims/{claim}/review-queue',headers=origin,json={'action':'request_information','reason':'Need video','expected_event_id':queue_event['id'] if queue_event else None})
assert queue.status_code==200, queue.text
with psycopg.connect(row_factory=dict_row) as conn:
    historic=conn.execute('''SELECT s.id,s.policy_context FROM claims.claim_review_queue_event q
        JOIN claims.review_source_snapshot s ON s.id=q.source_snapshot_id WHERE q.id=%s''',(queue.json()['event_id'],)).fetchone()
    assert historic['policy_context']['confirmation_id']==link_id
    assert historic['policy_context']['source_snapshot']['wording']['content']==version['content']
assert 'Synthetic test wording' in client.get(f'/claims/{claim}/review-snapshots/{historic["id"]}').text
with psycopg.connect() as conn:
    conn.execute('UPDATE claims.mem_policy SET car_model=car_model || %s WHERE id=%s',(' changed',target['policy_id']))
page=client.get(f'/claims?claim_id={claim}')
assert 'policy link is stale' in page.text and 'policy confirmation is stale' in page.text.lower()
assert client.get(f'/claims/{claim}/latest-assessment').json()['findings'][0]['verified'] is False
revoke=client.post(f'/claims/{claim}/policy-revocation',headers=origin,json={'confirmation_id':link_id,'reason':'Vehicle needs another review.'})
assert revoke.status_code==200, revoke.text
assert 'confirmation was withdrawn' in client.get(f'/claims?claim_id={claim}').text
assert 'Vehicle needs another review.' in client.get(history_url).text
print('Passed: member and vehicle matching, reviewer confirmation, test wording, sourced assessment, stale policy and withdrawal.')
