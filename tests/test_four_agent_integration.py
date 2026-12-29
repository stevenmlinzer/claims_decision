"""Four-agent integration against an isolated disposable PostgreSQL database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_AGENT_TEST') != 'true':
    raise RuntimeError('Only the isolated agent test database may be used')
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import auth
import first_decision
import main
from four_agents import AssessmentOutput, Citation, DraftOutput, IntakeOutput, RiskFlag, SourcedFinding

with psycopg.connect(row_factory=dict_row) as conn:
    claim=conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='member_collision'").fetchone()['claim_id']
    evidence=conn.execute("""INSERT INTO claims.claim_evidence (claim_id,evidence_type,evidence_description)
        VALUES (%s,'witness_statement','A possible injury was reported; the vehicle may be a total loss, and accounts contain suspicious inconsistencies.') RETURNING id""",(claim,)).fetchone()['id']
    before_final=conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(claim,)).fetchone()['n']


class FakeResponses:
    def __init__(self, change_source=False):
        self.roles=[]
        self.change_source=change_source

    def parse(self, **kwargs):
        schema=kwargs['text_format']; self.roles.append(schema.__name__)
        citation=Citation(source_id=f'evidence:{evidence}',quote='possible injury was reported')
        finding=SourcedFinding(finding='A witness reported a possible injury.',sources=[citation])
        if schema is IntakeOutput:
            output=IntakeOutput(findings=[finding],missing_information=[])
        elif schema is AssessmentOutput:
            output=AssessmentOutput(flags=[
                RiskFlag(category='injury',finding=finding.finding,sources=[citation]),
                RiskFlag(category='total_loss',finding='A witness mentioned a possible total loss.',
                         sources=[Citation(source_id=f'evidence:{evidence}',quote='may be a total loss')]),
                RiskFlag(category='fraud_indicator',finding='The accounts may contain inconsistencies.',
                         sources=[Citation(source_id=f'evidence:{evidence}',quote='suspicious inconsistencies')]),
            ],missing_information=[])
        elif schema is DraftOutput:
            if self.change_source:
                with psycopg.connect() as conn:
                    conn.execute('UPDATE claims.claim_evidence SET evidence_description=%s WHERE id=%s',
                                 ('The witness revised the injury account.',evidence))
            output=DraftOutput(rationale=finding,findings=[],certainty_score=57,missing_information=[])
        else:
            raise AssertionError('No policy is confirmed in this test')
        return SimpleNamespace(status='completed',model='fixture-model',output_parsed=output)


fake=FakeResponses()
result=first_decision.assess_claim(claim,client=SimpleNamespace(responses=fake))
assert fake.roles == ['IntakeOutput','AssessmentOutput','DraftOutput']
assert result['assessment_version']=='four-agents-v1'
assert result['agents']['coverage_check']['status']=='missing_confirmed_policy'
assert {flag['category'] for flag in result['agents']['claim_assessment']['flags']}=={'injury','total_loss','fraud_indicator'}
assert result['recommendation']=='refer_for_human_review' and result['certainty_score']==57
assert result['findings'][0]['sources'][0]['source_id']==f'evidence:{evidence}'
with psycopg.connect(row_factory=dict_row) as conn:
    saved=conn.execute('SELECT information_considered FROM claims.claim_assessment WHERE id=%s',(result['id'],)).fetchone()['information_considered']
    assert saved['source_fingerprint'] and saved['agents']['claim_assessment']['flags'][0]['category']=='injury'
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_final_decision WHERE claim_id=%s',(claim,)).fetchone()['n']==before_final

client=TestClient(main.app, follow_redirects=False)
auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{
    'sub':'fixture-reviewer','email':'reviewer@example.test','email_verified':True,
    'exp':int(time.time())+600,'cognito:groups':['police-investigation-reviewers']}})
assert client.get('/auth/callback?state=test&code=test').status_code==303
# Exercise the actual first-decision endpoint with a simulated model.
os.environ['FIRST_DECISION_ENABLED']='true'
real_assess=first_decision.assess_claim
endpoint_fake=FakeResponses()
first_decision.assess_claim=lambda claim_id: real_assess(claim_id,client=SimpleNamespace(responses=endpoint_fake))
try:
    response=client.post(f'/claims/{claim}/first-decision',headers={'Origin':'http://127.0.0.1:8000'})
    assert response.status_code==200, response.text
    assert response.json()['assessment_version']=='four-agents-v1'
    assert endpoint_fake.roles==['IntakeOutput','AssessmentOutput','DraftOutput']
finally:
    first_decision.assess_claim=real_assess
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code==200 and 'Four-agent review' in page.text
assert all(label in page.text for label in ('Injury indicator','Potential total loss','Possible fraud indicator'))
assert f'/claims/{claim}/evidence/{evidence}' in page.text
before=0
with psycopg.connect(row_factory=dict_row) as conn:
    before=conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(claim,)).fetchone()['n']
try:
    first_decision.assess_claim(claim,client=SimpleNamespace(responses=FakeResponses(change_source=True)))
except first_decision.AssessmentError:
    pass
else:
    raise AssertionError('Changed evidence was accepted')
with psycopg.connect(row_factory=dict_row) as conn:
    assert conn.execute('SELECT count(*) AS n FROM claims.claim_assessment WHERE claim_id=%s',(claim,)).fetchone()['n']==before
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code==200 and 'Earlier assessment' in page.text
print('Passed: ordered roles, injury citations, reviewer display, no final decision, and source-change rejection.')
