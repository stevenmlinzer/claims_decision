"""Test reviewer-scoped access using synthetic sessions and isolated mock data."""
import base64
import json
import os
import time
import unittest

from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner

if os.environ.get('MCP_SCOPING_INTEGRATION') == '1':
    os.environ.update(AUTH_SESSION_SECRET='x'*32, COGNITO_CLIENT_ID='test', COGNITO_CLIENT_SECRET='test',
                      COGNITO_ISSUER='https://example.invalid', COGNITO_DOMAIN='https://example.invalid')
    import main


def signed_session(groups):
    user = {'sub':'test-user', 'expires_at':int(time.time())+300, 'groups':groups, 'email':'test@example.invalid'}
    return TimestampSigner('x'*32).sign(base64.b64encode(json.dumps({'user':user}).encode())).decode()


@unittest.skipUnless(os.environ.get('MCP_SCOPING_INTEGRATION') == '1', 'Requires isolated scoped mock containers')
class ScopedReviewEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, base_url='http://127.0.0.1:8000')
        self.headers = {'Origin':'http://127.0.0.1:8000'}

    def tearDown(self):
        self.client.close()

    def test_signed_reviewer_gets_only_selected_claim(self):
        self.client.cookies.set('claimdesk_session', signed_session(['police-investigation-reviewers']))
        response = self.client.post('/claims/1/mock-sources', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['claim']['untrusted_evidence']['claim']['id'], 1)
        self.assertEqual(body['documents']['claim_id'], 1)
        self.assertEqual(body['candidate_policies']['claim_id'], 1)
        self.assertNotIn('OTHER_SECRET', response.text)
        self.assertNotIn('file_content', response.text)
        self.assertNotIn('token', body)

    def test_evaluator_and_anonymous_user_are_denied(self):
        self.assertEqual(self.client.post('/claims/1/mock-sources', headers=self.headers).status_code, 401)
        self.client.cookies.set('claimdesk_session', signed_session(['claim-evaluators']))
        self.assertEqual(self.client.post('/claims/1/mock-sources', headers=self.headers).status_code, 403)

if __name__ == '__main__':
    unittest.main()
