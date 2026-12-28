"""Reviewer queue transitions against the disposable test database only."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_QUEUE_TEST') != 'true':
    raise RuntimeError('Only the isolated queue test database may be used')
import time
from unittest.mock import AsyncMock
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import auth, main
from police_review import claim_police_status, claim_review_fingerprint, claim_source_fingerprint

client=TestClient(main.app, follow_redirects=False)

def login(groups):
    auth.oauth.cognito.authorize_access_token=AsyncMock(return_value={'userinfo':{'sub':'queue-reviewer',
        'email':'queue@example.test','email_verified':True,'exp':int(time.time())+300,'cognito:groups':groups}})
    assert client.get('/auth/callback?state=test&code=test').status_code==303

with psycopg.connect(row_factory=dict_row) as conn:
    undecided=conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='investigation_inconclusive'").fetchone()['claim_id']
    decided=conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='investigation_strong_claimant'").fetchone()['claim_id']
    last=conn.execute('SELECT event_type,final_decision_id FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(decided,)).fetchone()
    assert last and last['event_type']=='decision_recorded'
    decided_count=conn.execute('SELECT count(*) n FROM claims.claim_final_decision WHERE claim_id=%s',(decided,)).fetchone()['n']

origin={'Origin':'http://127.0.0.1:8000'}
def event_id(claim):
    with psycopg.connect(row_factory=dict_row) as conn:
        last=conn.execute('SELECT id FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(claim,)).fetchone()
        return last['id'] if last else None

def post(claim,action,reason,expected,headers=origin):
    return client.post(f'/claims/{claim}/review-queue',headers=headers,json={'action':action,'reason':reason,'expected_event_id':expected})

assert client.post(f'/claims/{undecided}/review-queue',json={'action':'request_information','reason':'Need video','expected_event_id':None}).status_code==401
login(['claim-evaluators'])
assert post(undecided,'request_information','Need video',None).status_code==403
login(['police-investigation-reviewers','claim-evaluators'])
assert post(undecided,'request_information','  \n ',None).status_code==422
assert post(undecided,'request_information','Need video',None,{'Origin':'http://evil.example'}).status_code==403
assert post(999999,'request_information','Need video',None).status_code==404
assert post(undecided,'ready_for_review','',None).status_code==409
r=post(undecided,'request_information','<script>Need video</script>',None)
assert r.status_code==200 and r.json()['status']=='information_needed'
first=event_id(undecided)
with psycopg.connect(row_factory=dict_row) as conn:
    event=conn.execute('SELECT reason,source_snapshot_id FROM claims.claim_review_queue_event WHERE id=%s',(first,)).fetchone()
    assert event['reason']=='<script>Need video</script>' and event['source_snapshot_id']
    defer_snapshot=event['source_snapshot_id']
    snapshot=conn.execute('SELECT evidence FROM claims.review_source_snapshot WHERE id=%s',(defer_snapshot,)).fetchone()
    assert len(snapshot['evidence']) > 0
snapshot_url=f'/claims/{undecided}/review-snapshots/{defer_snapshot}'
assert client.get(snapshot_url).status_code == 200
assert client.get(f'/claims/{decided}/review-snapshots/{defer_snapshot}').status_code == 404
assert post(undecided,'request_information','Need policy',None).status_code==409
page=client.get(f'/claims?status=information_needed&q={undecided}')
assert page.status_code==200 and f'Claim #{undecided}' in page.text
assert 'More information needed' in page.text and '&lt;script&gt;Need video&lt;/script&gt;' in page.text
assert 'Move back to review' in page.text
assert snapshot_url in page.text
r=post(undecided,'request_information','Need policy terms',first)
assert r.status_code==200
second=event_id(undecided)
assert post(undecided,'ready_for_review','Documents received',second).status_code==200
page=client.get(f'/claims?status=information_needed&q={undecided}')
assert 'No claims found.' in page.text
with psycopg.connect() as conn:
    assert conn.execute('SELECT count(*) FROM claims.claim_review_queue_event WHERE claim_id=%s',(undecided,)).fetchone()[0]==3

# A previously recorded final decision stays recorded, but returning a claim to
# the queue removes it from current evaluation until a new decision is recorded.
report=client.get('/review-insights?population=golden').text
assert f'/claims?claim_id={decided}' in report
previous=event_id(decided)
assert post(decided,'request_information','Need additional traffic video',previous).status_code==200
pending=event_id(decided)
with psycopg.connect(row_factory=dict_row) as conn:
    assert conn.execute('SELECT count(*) n FROM claims.claim_final_decision WHERE claim_id=%s',(decided,)).fetchone()['n']==decided_count
    assessment=conn.execute('SELECT id FROM claims.claim_assessment WHERE claim_id=%s ORDER BY assessed_at DESC,id DESC LIMIT 1',(decided,)).fetchone()['id']
    reports=claim_police_status(conn,decided)
    fingerprint=claim_review_fingerprint(assessment,reports,claim_source_fingerprint(conn,decided))
assert f'/claims?claim_id={decided}' not in client.get('/review-insights?population=golden').text
payload={'decision':'cover','assessment_id':assessment,'expected_fingerprint':fingerprint,'expected_queue_event_id':pending,'acknowledged':True,'note':'Final reviewer reason'}
assert client.post(f'/claims/{decided}/final-decision',headers=origin,json=payload).status_code==409
assert post(decided,'ready_for_review','Additional video reviewed',pending).status_code==200
resumed=event_id(decided)
payload['expected_queue_event_id']=resumed
response=client.post(f'/claims/{decided}/final-decision',headers=origin,json=payload)
assert response.status_code==200, response.text
with psycopg.connect(row_factory=dict_row) as conn:
    last=conn.execute('SELECT event_type,final_decision_id FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(decided,)).fetchone()
    assert last['event_type']=='decision_recorded' and last['final_decision_id']==response.json()['decision_id']
    assert conn.execute('SELECT count(*) n FROM claims.claim_final_decision WHERE claim_id=%s',(decided,)).fetchone()['n']==decided_count+1
assert f'/claims?claim_id={decided}' in client.get('/review-insights?population=golden').text
print('Passed: reviewer-only queue, reasons, filtering, optimistic locking, history, prior decisions, and evaluation exclusion.')
