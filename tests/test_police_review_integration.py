"""End-to-end police review checks against an isolated disposable database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_REVIEW_TEST') != 'true':
    raise RuntimeError('Only the isolated police review test database may be used')
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from agent_test_fakes import fake_agent_response
import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import auth
import main
import first_decision
from police_review import report_fingerprint

origin = 'http://127.0.0.1:8000'
with psycopg.connect(row_factory=dict_row) as conn:
    claim = conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='investigation_strong_claimant'").fetchone()['claim_id']
    report = conn.execute("SELECT id FROM claims.claim_evidence WHERE claim_id=%s AND evidence_type='police_report'", (claim,)).fetchone()['id']
    nonpolice = conn.execute("SELECT id FROM claims.claim_evidence WHERE claim_id=%s AND evidence_type='claimant_statement'", (claim,)).fetchone()['id']
    other = conn.execute("SELECT claim_id FROM test_fixtures.golden_claims WHERE scenario='investigation_conflicting_reports'").fetchone()['claim_id']
    other_reports = conn.execute("SELECT id FROM claims.claim_evidence WHERE claim_id=%s AND evidence_type='police_report' ORDER BY id", (other,)).fetchall()
    assert len(other_reports) == 2

path = f'/claims/{claim}/evidence/{report}'
endpoint = path + '/police-review'
client = TestClient(main.app, follow_redirects=False)
assert client.get(path).status_code == 303
assert client.get(f'/claims/{claim}/review-snapshots/1').status_code == 303
assert client.post(endpoint, json={'action':'approve','expected_fingerprint':'0'*64}).status_code == 401

def sign_in(groups, sub):
    auth.oauth.cognito.authorize_access_token = AsyncMock(return_value={'userinfo': {
        'sub': sub, 'email': sub + '@example.test', 'email_verified': True,
        'exp': int(time.time()) + 600, 'cognito:groups': groups}})
    assert client.get('/auth/callback?state=test&code=test').status_code == 303

def fingerprint():
    with psycopg.connect(row_factory=dict_row) as conn:
        e = conn.execute('SELECT * FROM claims.claim_evidence WHERE id=%s AND claim_id=%s', (report,claim)).fetchone()
        docs = conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s AND evidence_id=%s ORDER BY id', (claim,report)).fetchall()
        return report_fingerprint(e, docs)

def post(action, fp, note='Reviewed the report', path=endpoint, origin_header=origin):
    return client.post(path, headers={'Origin':origin_header}, json={'action':action,'expected_fingerprint':fp,'note':note})

sign_in([], 'nonreviewer')
r=client.get(path)
assert r.status_code == 200 and 'Status: Awaiting review' in r.text and 'Only designated' in r.text
assert 'id="review-action"' not in r.text
assert post('approve',fingerprint()).status_code == 403
sign_in(['police-investigation-reviewers'], 'reviewer-one')
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code == 200 and 'Review police investigation' in page.text
r=client.get(path)
assert r.status_code == 200 and 'Approve investigation' in r.text and 'Related documents' in r.text
assert post('approve', fingerprint(), origin_header='http://evil.example').status_code == 403
assert post('approve', fingerprint(), path=f'/claims/{other}/evidence/{report}/police-review').status_code == 404
assert post('approve', fingerprint(), path=f'/claims/{claim}/evidence/{nonpolice}/police-review').status_code == 404
assert post('approve','0'*64).status_code == 409
assert post('withdraw',fingerprint()).status_code == 409
assert post('approve',fingerprint(), note='   ').status_code == 422
r=post('approve',fingerprint(),'<script>review note</script>')
assert r.status_code == 200 and r.json()['status'] == 'approved'
assert post('approve',fingerprint()).status_code == 409
page=client.get(path).text
assert 'Status: Approved' in page and 'reviewer-one@example.test' in page and '&lt;script&gt;' in page
with psycopg.connect() as conn:
    record=conn.execute('SELECT action,reviewer_sub,source_snapshot_id FROM claims.police_investigation_review WHERE evidence_id=%s', (report,)).fetchone()
    assert record[:2] == ('approved','reviewer-one') and record[2]
    police_snapshot=record[2]
    historical_doc=conn.execute('SELECT id,file_content FROM claims.review_source_document WHERE snapshot_id=%s ORDER BY id LIMIT 1',(police_snapshot,)).fetchone()
    assert historical_doc
    conn.execute("UPDATE claims.claim_document SET file_content=%s WHERE evidence_id=%s",(b'modified report',report))
    conn.commit()
snapshot_url=f'/claims/{claim}/review-snapshots/{police_snapshot}'
assert snapshot_url in client.get(path).text
assert client.get(snapshot_url).status_code == 200
assert client.get(f'/claims/{other}/review-snapshots/{police_snapshot}').status_code == 404
historic=client.get(f'{snapshot_url}/documents/{historical_doc[0]}')
assert historic.status_code == 200 and historic.content == bytes(historical_doc[1])
assert client.get(f'/claims/{other}/review-snapshots/{police_snapshot}/documents/{historical_doc[0]}').status_code == 404
assert 'Changed since approval' in client.get(path).text
assert post('withdraw',fingerprint()).status_code == 409
sign_in(['police-investigation-reviewers'], 'reviewer-two')
assert post('approve',fingerprint(), 'Reviewed the updated report').status_code == 200
assert post('withdraw',fingerprint(), 'Requires further review').status_code == 200
assert 'Status: Approval withdrawn' in client.get(path).text
with psycopg.connect() as conn:
    assert conn.execute('SELECT count(*) FROM claims.police_investigation_review WHERE evidence_id=%s',(report,)).fetchone()[0] == 3
    assert conn.execute('SELECT count(*) FROM claims.police_investigation_review WHERE evidence_id=%s',(other_reports[0]['id'],)).fetchone()[0] == 0

class FakeResponses:
    def parse(self, **kwargs):
        self.input = json.loads(kwargs['input'][1]['content'])
        finding = first_decision.Finding(finding='The claimant describes stopping.', sources=[first_decision.EvidenceExcerpt(source_id=f'evidence:{nonpolice}', quote='I stopped at the stop sign')])
        return fake_agent_response(kwargs['text_format'], finding)

fake=SimpleNamespace(responses=FakeResponses())
result=first_decision.assess_claim(claim, client=fake)
assert result['recommendation'] == 'refer_for_human_review'
assert result['certainty_score'] == 50
assert result['findings'][0]['sources'][0]['source_id'] == f'evidence:{nonpolice}'
page = client.get(f'/claims?claim_id={claim}')
assert 'The claimant describes stopping.' in page.text
assert f'/claims/{claim}/evidence/{nonpolice}' in page.text
assert 'I stopped at the stop sign' in page.text
assert client.get(f'/claims/{claim}/latest-assessment').json()['findings'][0]['verified'] is True
with psycopg.connect() as conn:
    original = conn.execute('SELECT evidence_description FROM claims.claim_evidence WHERE id=%s', (nonpolice,)).fetchone()[0]
    conn.execute('UPDATE claims.claim_evidence SET evidence_description=%s WHERE id=%s', ('Changed source', nonpolice))
assert client.get(f'/claims/{claim}/latest-assessment').json()['findings'][0]['verified'] is False
assert 'A saved finding can no longer be verified' in client.get(f'/claims?claim_id={claim}').text
with psycopg.connect() as conn:
    conn.execute('UPDATE claims.claim_evidence SET evidence_description=%s WHERE id=%s', (original, nonpolice))
assert {'evidence_id':report,'status':'withdrawn'} in result['police_review_status']
assert any('review and approve' in x for x in result['missing_information'])
assert fake.responses.input['police_review_status'] == result['police_review_status']
assert 'reviewer-one@example.test' not in json.dumps(fake.responses.input)
print('Passed: access control, versioned approval, withdrawal, cross-claim checks, escaping, and assessment status.')

# Final coverage decisions must be made by a designated person and linked to the
# latest assessment and currently approved police investigation version.
from police_review import claim_police_status, claim_review_fingerprint, claim_source_fingerprint

def final_payload(target_claim, assessment_id, decision='cover'):
    with psycopg.connect(row_factory=dict_row) as conn:
        reports = claim_police_status(conn,target_claim)
        fp = claim_review_fingerprint(assessment_id,reports,claim_source_fingerprint(conn,target_claim))
        latest = conn.execute('SELECT id FROM claims.claim_review_queue_event WHERE claim_id=%s ORDER BY id DESC LIMIT 1',(target_claim,)).fetchone()
    return {'assessment_id':assessment_id,'decision':decision,'expected_fingerprint':fp,'expected_queue_event_id':latest['id'] if latest else None,'acknowledged':True,'note':'Human reviewer examined the claim.'}

assessment_id = result['id']
final_url=f'/claims/{claim}/final-decision'
sign_in([], 'not-designated')
assert client.post(final_url, headers={'Origin':origin}, json=final_payload(claim,assessment_id)).status_code == 403
sign_in(['police-investigation-reviewers'], 'reviewer-two')
r=client.get(f'/claims?claim_id={claim}')
assert r.status_code == 200 and 'Every police report on this claim' in r.text
assert client.post(final_url, headers={'Origin':origin}, json=final_payload(claim,assessment_id)).status_code == 409
assert post('approve',fingerprint(),'Investigation reviewed').status_code == 200
payload=final_payload(claim,assessment_id)
for missing in ({key:value for key,value in payload.items() if key != 'note'}, {**payload,'note':''}, {**payload,'note':'  \n\t '}):
    assert client.post(final_url, headers={'Origin':origin}, json=missing).status_code == 422
assert client.post(final_url, headers={'Origin':'http://evil.example'}, json=payload).status_code == 403
assert client.post(final_url, headers={'Origin':origin}, json={**payload,'acknowledged':False}).status_code == 422
assert client.post(final_url, headers={'Origin':origin}, json={**payload,'expected_fingerprint':'0'*64}).status_code == 409
page=client.get(f'/claims?claim_id={claim}')
assert page.status_code == 200 and 'Record final decision: Cover' in page.text
r=client.post(final_url, headers={'Origin':origin}, json=payload)
assert r.status_code == 200 and r.json()['decision']=='cover'
assert client.post(final_url, headers={'Origin':origin}, json=payload).status_code == 409
page=client.get(f'/claims?claim_id={claim}').text
assert 'Last recorded decision: Cover' in page and 'reviewer-two@example.test' in page
with psycopg.connect(row_factory=dict_row) as conn:
    saved=conn.execute('SELECT * FROM claims.claim_final_decision WHERE claim_id=%s',(claim,)).fetchone()
    assert saved['assessment_id']==assessment_id and saved['reviewer_sub']=='reviewer-two'
    assert saved['police_review_snapshot'][0]['status']=='approved'
    assert saved['note']=='Human reviewer examined the claim.' and saved['source_snapshot_id']
    decision_snapshot=saved['source_snapshot_id']
    saved_evidence=conn.execute('SELECT evidence FROM claims.review_source_snapshot WHERE id=%s',(decision_snapshot,)).fetchone()['evidence']
    old_statement=next(item['evidence_description'] for item in saved_evidence if item['id']==nonpolice)
    conn.execute("UPDATE claims.claim_evidence SET evidence_description=evidence_description || ' Updated.' WHERE id=%s", (nonpolice,))
    conn.commit()
snapshot_page=client.get(f'/claims/{claim}/review-snapshots/{decision_snapshot}')
assert snapshot_page.status_code == 200 and old_statement in snapshot_page.text
assert f'/claims/{claim}/review-snapshots/{decision_snapshot}' in client.get(f'/claims?claim_id={claim}').text
assert 'claim information, assessment, evidence, or police review has changed' in client.get(f'/claims?claim_id={claim}').text
assert client.post(final_url, headers={'Origin':origin}, json=payload).status_code == 409
changed_payload=final_payload(claim,assessment_id,'do_not_cover')
assert client.post(final_url, headers={'Origin':origin}, json=changed_payload).status_code == 409
# A source change requires a new grounded assessment before the next final decision.
updated=first_decision.assess_claim(claim, client=fake)
changed_payload=final_payload(claim,updated['id'],'do_not_cover')
assert client.post(final_url, headers={'Origin':origin}, json=changed_payload).status_code == 200
with psycopg.connect() as conn:
    assert conn.execute('SELECT count(*) FROM claims.claim_final_decision WHERE claim_id=%s',(claim,)).fetchone()[0]==2

# A second claim with two police reports requires both approvals; any designated
# reviewer can approve reports on any claim, with no per-claim assignment.
with psycopg.connect() as conn:
    second_assessment=conn.execute("""INSERT INTO claims.claim_assessment (claim_id,recommendation,certainty_score,explanation,information_considered,referral_reason,model_version,policy_version)
        VALUES (%s,'refer_for_human_review',50,'Human review is needed.','{"assessment_version":"extractive-v2"}'::jsonb,'Conflicting reports','test','test') RETURNING id""",(other,)).fetchone()[0]
    conn.commit()
def report_fp(target_claim, evidence_id):
    with psycopg.connect(row_factory=dict_row) as conn:
        ev=conn.execute('SELECT * FROM claims.claim_evidence WHERE claim_id=%s AND id=%s',(target_claim,evidence_id)).fetchone()
        docs=conn.execute('SELECT * FROM claims.claim_document WHERE claim_id=%s AND evidence_id=%s ORDER BY id',(target_claim,evidence_id)).fetchall()
        return report_fingerprint(ev,docs)
for idx, row in enumerate(other_reports):
    evidence_id=row['id']
    other_endpoint=f'/claims/{other}/evidence/{evidence_id}/police-review'
    assert post('approve',report_fp(other,evidence_id),path=other_endpoint).status_code == 200
    if idx == 0:
        assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,second_assessment)).status_code == 409
assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,second_assessment)).status_code == 200
print('Passed: designated final decisions, human acknowledgement, report approval gate, version changes, and decision history.')

# A police document not linked to a police-report evidence item cannot bypass review.
with psycopg.connect() as conn:
    loose_doc=conn.execute("""INSERT INTO claims.claim_document (claim_id,document_type,file_name,content_type,file_content)
        VALUES (%s,'police_report','unlinked.txt','text/plain',%s) RETURNING id""", (other,b'unlinked police report')).fetchone()[0]
    conn.commit()
page=client.get(f'/claims?claim_id={other}').text
assert f'Police document #{loose_doc}' in page and 'Must be linked' in page
assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,second_assessment,'do_not_cover')).status_code == 409
with psycopg.connect() as conn:
    conn.execute('UPDATE claims.claim_document SET evidence_id=%s WHERE id=%s',(other_reports[0]['id'],loose_doc))
    conn.commit()
assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,second_assessment,'do_not_cover')).status_code == 409
assert post('approve',report_fp(other,other_reports[0]['id']),path=f'/claims/{other}/evidence/{other_reports[0]["id"]}/police-review').status_code == 200
assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,second_assessment,'do_not_cover')).status_code == 200
print('Passed: unlinked police documents cannot bypass investigation approval.')

# Earlier model-generated explanations may claim coverage was confirmed without
# a verified policy link. They cannot be used for a final coverage decision.
with psycopg.connect() as conn:
    legacy=conn.execute("""INSERT INTO claims.claim_assessment (claim_id,recommendation,certainty_score,explanation,information_considered,referral_reason,model_version,policy_version)
        VALUES (%s,'refer_for_human_review',50,'UNSAFE LEGACY COVERAGE CONFIRMED','{}'::jsonb,'Review','test','test') RETURNING id""",(other,)).fetchone()[0]
    conn.commit()
page=client.get(f'/claims?claim_id={other}').text
assert 'This earlier assessment may contain unreliable coverage wording' in page
assert 'UNSAFE LEGACY COVERAGE CONFIRMED' not in page
assert client.post(f'/claims/{other}/final-decision',headers={'Origin':origin},json=final_payload(other,legacy,'cover')).status_code == 409
print('Passed: earlier assessments cannot be used as a final decision basis.')
