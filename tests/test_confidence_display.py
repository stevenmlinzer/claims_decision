"""Confidence display against a disposable test database."""
import os
if os.getenv('PGHOST') != 'claim-review-test-db' or os.getenv('ALLOW_ISOLATED_CONFIDENCE_TEST') != 'true':
    raise RuntimeError('Only the isolated confidence test database may be used')

import time
from unittest.mock import AsyncMock
import psycopg
from fastapi.testclient import TestClient
import auth, main

client = TestClient(main.app, follow_redirects=False)
auth.oauth.cognito.authorize_access_token = AsyncMock(return_value={'userinfo': {
    'sub': 'confidence-reviewer', 'email': 'reviewer@example.test', 'email_verified': True,
    'exp': int(time.time()) + 300, 'cognito:groups': ['police-investigation-reviewers']}})
assert client.get('/auth/callback?state=test&code=test').status_code == 303

with psycopg.connect() as conn:
    current, earlier, empty = [r[0] for r in conn.execute('''SELECT c.id FROM claims.claim c
        WHERE NOT EXISTS (SELECT 1 FROM claims.claim_assessment a WHERE a.claim_id=c.id)
        ORDER BY c.id LIMIT 3''').fetchall()]
    for claim, score, metadata in [(current, 75, '{}'), (current, 85, '{"assessment_version":"extractive-v2"}'),
                                    (earlier, 70, '{}')]:
        conn.execute('''INSERT INTO claims.claim_assessment
            (claim_id, recommendation, certainty_score, explanation, information_considered, referral_reason, model_version, policy_version)
            VALUES (%s, 'refer_for_human_review', %s, 'Fixture', %s::jsonb, 'Fixture', 'fixture', 'fixture')''',
            (claim, score, metadata))

page = client.get(f'/claims?q={current}&claim_id={current}')
assert page.status_code == 200, page.text
assert f'id="confidence-{current}">First-decision confidence: 85.00/100' in page.text
assert 'Confidence in preliminary recommendation: 85.00/100' in page.text
assert 'Recommendation: Refer for human review' in page.text
assert 'not the probability of coverage' in page.text

# A selected claim still shows its assessment when it is outside the filtered list.
page = client.get(f'/claims?q=not-a-real-claim&claim_id={current}')
assert 'No claims found.' in page.text and 'Confidence in preliminary recommendation: 85.00/100' in page.text

page = client.get(f'/claims?q={earlier}&claim_id={earlier}')
assert f'id="confidence-{earlier}">First-decision confidence: 70.00/100 · Earlier assessment' in page.text
assert 'Earlier assessment: its coverage wording may be unreliable.' in page.text
page = client.get(f'/claims?q={empty}&claim_id={empty}')
assert f'id="confidence-{empty}">First-decision confidence: Not available' in page.text
assert 'No saved first-decision assessment yet.' in page.text
print('Passed: latest confidence, off-page selection, legacy warning, and no-assessment display.')
