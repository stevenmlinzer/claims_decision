"""End-to-end failure tests; run only with the isolated synthetic Docker stack."""
import asyncio
import base64
import json
import os
import time
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

# These values sign synthetic test sessions in the disposable application container.
os.environ.update(AUTH_SESSION_SECRET='x' * 32, COGNITO_CLIENT_ID='test', COGNITO_CLIENT_SECRET='test',
                  COGNITO_ISSUER='https://example.invalid', COGNITO_DOMAIN='https://example.invalid')
import main

BASE = 'http://boundary:8000'
PHASE = os.environ.get('FAULT_TEST_PHASE', '')
DOC_MARKER = 'OTHER_CLAIM_PRIVATE_DOCUMENT'
POLICY_MARKER = 'OTHER_MEMBER_PRIVATE_POLICY'


def signed_reviewer_session():
    user = {'sub':'synthetic-reviewer', 'expires_at':int(time.time()) + 300,
            'groups':['police-investigation-reviewers']}
    return TimestampSigner('x' * 32).sign(base64.b64encode(json.dumps({'user': user}).encode())).decode()


async def inspect_target(claim_id, tool):
    """Prove the assigned claim loads and inspect the specific failing tool."""
    app_key = Path(os.environ['MCP_APP_KEY_FILE']).read_text(encoding='utf-8').strip()
    async with httpx.AsyncClient(timeout=10, trust_env=False) as control:
        response = await control.post(BASE + '/internal/assignments', headers={'X-Claimdesk-App-Key':app_key},
                                      json={'claim_id':claim_id, 'subject':'synthetic-test',
                                            'user_expires_at':int(time.time()) + 60})
        response.raise_for_status()
        token = response.json()['token']
        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False,
                                         headers={'Authorization':'Bearer ' + token}) as transport:
                async with streamable_http_client(BASE + '/mcp', http_client=transport) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        claim = await session.call_tool('get_claim', {'claim_id':claim_id})
                        if tool == 'get_claim':
                            return claim.isError, str(claim.content)
                        if claim.isError:
                            raise AssertionError('The assigned claim did not load; the test did not reach its target')
                        if tool == 'get_candidate_policies':
                            docs = await session.call_tool('list_documents', {'claim_id':claim_id})
                            if docs.isError:
                                raise AssertionError('The documents step failed before the policy test')
                        result = await session.call_tool(tool, {'claim_id':claim_id})
                        return result.isError, str(result.content)
        finally:
            revoked = await control.post(BASE + '/internal/revoke', headers={'X-Claimdesk-App-Key':app_key},
                                         json={'token':token})
            revoked.raise_for_status()


def reviewer_response(claim_id):
    with TestClient(main.app, base_url='http://127.0.0.1:8000') as client:
        client.cookies.set('claimdesk_session', signed_reviewer_session())
        return client.post(f'/claims/{claim_id}/mock-sources', headers={'Origin':'http://127.0.0.1:8000'})


@unittest.skipUnless(PHASE == 'normal', 'Requires the normal isolated test phase')
class IncorrectSourcesTests(unittest.TestCase):
    def test_control_case_returns_only_the_selected_claim(self):
        response = reviewer_response(100)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['claim']['untrusted_evidence']['claim']['id'], 100)
        self.assertEqual(body['documents']['claim_id'], 100)
        self.assertEqual(body['candidate_policies']['claim_id'], 100)
        self.assertEqual(len(body['documents']['documents']), 1)
        self.assertEqual(len(body['candidate_policies']['candidate_policies']), 1)
        self.assertNotIn(DOC_MARKER, response.text)
        self.assertNotIn(POLICY_MARKER, response.text)

    def test_document_for_another_claim_is_rejected(self):
        failed, content = asyncio.run(inspect_target(101, 'list_documents'))
        self.assertTrue(failed, 'Wrong-claim document was accepted')
        self.assertNotIn(DOC_MARKER, content)
        response = reviewer_response(101)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail'], 'Scoped mock sources are unavailable.')
        self.assertNotIn(DOC_MARKER, response.text)
        self.assertNotIn('untrusted_evidence', response.text)

    def test_policy_for_another_member_is_rejected(self):
        failed, content = asyncio.run(inspect_target(102, 'get_candidate_policies'))
        self.assertTrue(failed, 'Wrong-member policy was accepted')
        self.assertNotIn(POLICY_MARKER, content)
        response = reviewer_response(102)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail'], 'Scoped mock sources are unavailable.')
        self.assertNotIn(POLICY_MARKER, response.text)
        self.assertNotIn('untrusted_evidence', response.text)


@unittest.skipUnless(PHASE == 'service_down', 'Requires the interrupted-service test phase')
class ServiceInterruptionTests(unittest.TestCase):
    def test_service_interruption_fails_closed(self):
        service = os.environ.get('FAULT_TEST_DOWN', '')
        tools = {'claims':'get_claim', 'documents':'list_documents', 'policies':'get_candidate_policies'}
        if service in tools:
            failed, _ = asyncio.run(inspect_target(100, tools[service]))
            self.assertTrue(failed, f'{service} request succeeded while its service was stopped')
        elif service != 'boundary':
            self.fail('An isolated service must be selected for the interruption test')
        response = reviewer_response(100)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail'], 'Scoped mock sources are unavailable.')
        self.assertNotIn('untrusted_evidence', response.text)


if __name__ == '__main__':
    if PHASE not in ('normal', 'service_down'):
        raise SystemExit('Set FAULT_TEST_PHASE to normal or service_down in the isolated test stack')
    unittest.main(verbosity=2)
