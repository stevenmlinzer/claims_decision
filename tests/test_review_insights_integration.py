"""Integration checks for evaluator-only insights on a disposable database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_FEEDBACK_TEST') != 'true':
    raise RuntimeError('Only the isolated feedback test database may be used')
import time
from unittest.mock import AsyncMock
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi.testclient import TestClient
import auth, main
from police_review import claim_police_status, claim_review_fingerprint, claim_source_fingerprint

client=TestClient(main.app,follow_redirects=False)
assert client.get('/review-insights').status_code==303

def login(groups):
    auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'test-reviewer',
        'email':'reviewer@example.test','email_verified':True,'exp':int(time.time())+300,'cognito:groups':groups}})
    assert client.get('/auth/callback?state=test&code=test').status_code==303

login([])
assert client.get('/review-insights').status_code==403
login(['police-investigation-reviewers'])
assert client.get('/review-insights').status_code==403
assert 'Evaluation insights' not in client.get('/claims').text
login(['claim-evaluators'])
assert client.get('/claims').status_code==200 and 'Evaluation insights' in client.get('/claims').text
assert client.get('/review-insights').status_code==200
with psycopg.connect() as conn:
    claim, report = conn.execute("SELECT f.claim_id,e.id FROM test_fixtures.golden_claims f JOIN claims.claim_evidence e ON e.claim_id=f.claim_id WHERE f.scenario='investigation_strong_claimant' AND e.evidence_type='police_report'").fetchone()
page=client.get(f'/claims/{claim}/evidence/{report}')
assert page.status_code == 200 and 'id=\"review-action\"' not in page.text
origin={'Origin':'http://127.0.0.1:8000'}
assert client.post(f'/claims/{claim}/evidence/{report}/police-review',headers=origin,json={'action':'approve','expected_fingerprint':'0'*64}).status_code==403
assert client.post(f'/claims/{claim}/final-decision',headers=origin,json={'decision':'cover','assessment_id':1,'expected_fingerprint':'0'*64,'expected_queue_event_id':None,'acknowledged':True,'note':'test'}).status_code==403
login(['claim-evaluators','police-investigation-reviewers'])
assert client.get('/review-insights').status_code==200
assert client.post('/claims/999999/evidence/999999/police-review',headers=origin,json={'action':'approve','expected_fingerprint':'0'*64}).status_code==404
login(['claim-evaluators'])


def make_case(name, recommendation, human, score, reason, *, stale=False, preceding=False):
    with psycopg.connect(row_factory=dict_row) as conn:
        claim=conn.execute('''INSERT INTO claims.claim
            (incident_datetime,incident_address,incident_city,incident_state,claimant_first_name,claimant_last_name,
             claimant_address,claimant_city,claimant_state)
            VALUES ('2025-06-16 12:00','Test','Test','CA','Eval',%s,'Test','Test','CA') RETURNING id''',(name,)).fetchone()['id']
        assessment=conn.execute('''INSERT INTO claims.claim_assessment
            (claim_id,recommendation,certainty_score,explanation,information_considered,referral_reason,model_version,policy_version)
            VALUES (%s,%s,%s,'Test assessment',%s,%s,'test-model','test-policy') RETURNING id''',
            (claim,recommendation,score,Jsonb({'assessment_version':'extractive-v2','rule_reason':'structured vehicle identifier missing'}),
             'Needs review' if recommendation=='refer_for_human_review' else None)).fetchone()['id']
        reports=claim_police_status(conn,claim)
        fingerprint=claim_review_fingerprint(assessment,reports,claim_source_fingerprint(conn,claim))
        if preceding:
            conn.execute('''INSERT INTO claims.claim_final_decision
                (claim_id,assessment_id,decision,reviewer_sub,note,police_review_snapshot,review_fingerprint)
                VALUES (%s,%s,'do_not_cover','reviewer','Older review',%s,%s)''', (claim,assessment,Jsonb(reports),fingerprint))
        conn.execute('''INSERT INTO claims.claim_final_decision
            (claim_id,assessment_id,decision,reviewer_sub,note,police_review_snapshot,review_fingerprint)
            VALUES (%s,%s,%s,'reviewer',%s,%s,%s)''',(claim,assessment,human,reason,Jsonb(reports),fingerprint))
        if stale:
            conn.execute("UPDATE claims.claim SET incident_city='Changed' WHERE id=%s",(claim,))
        conn.commit()
        return claim

make_case('Match','cover','cover',90,'Human review: supported',preceding=True)
make_case('Mismatch','cover','do_not_cover',49.5,'Human review: different result')
referral=make_case('Referral','refer_for_human_review','cover',75,'<script>untrusted reason</script>')
make_case('Stale','do_not_cover','cover',80,'Changed since decision',stale=True)
page=client.get('/review-insights')
assert page.status_code==200
assert 'Comparable cover or do-not-cover recommendations: <strong>2</strong>' in page.text
assert 'Agreements: <strong>1</strong>' in page.text and 'Disagreements: <strong>1</strong>' in page.text
assert 'Referred for human review: <strong>1</strong>' in page.text
assert '&lt;script&gt;untrusted reason&lt;/script&gt;' in page.text and '<script>untrusted reason</script>' not in page.text
assert 'Changed since decision</strong>' not in page.text
assert f'/claims?claim_id={referral}' in page.text
assert 'No changes are applied automatically' in page.text
assert client.get('/review-insights?population=golden').status_code==200
assert client.get('/review-insights?population=wrong').status_code==422
print('Passed: evaluator-only access, reviewer separation, current and stale decisions, confidence comparisons, referrals, escaping, and separated golden cases.')
