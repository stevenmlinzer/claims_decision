"""Exercise real MCP, assignment, and mock authorization; uses synthetic claim IDs 1 and 2."""
import asyncio
import json
import os
from pathlib import Path
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = 'http://127.0.0.1:8000'


def contents(result):
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


async def verify_claim(token, allowed, forbidden, forbidden_doc_id):
    async with httpx.AsyncClient(timeout=10, trust_env=False, headers={'Authorization': 'Bearer ' + token}) as client:
        async with streamable_http_client(BASE + '/mcp', http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = {item.name for item in (await session.list_tools()).tools}
                assert names == {'get_claim', 'list_documents', 'get_document', 'get_candidate_policies'}
                own = await session.call_tool('get_claim', {'claim_id': allowed})
                assert not own.isError and contents(own)['untrusted_evidence']['claim']['id'] == allowed
                other = await session.call_tool('get_claim', {'claim_id': forbidden})
                assert other.isError
                assert (await session.call_tool('list_documents', {'claim_id': forbidden})).isError
                assert (await session.call_tool('get_candidate_policies', {'claim_id': forbidden})).isError
                docs = await session.call_tool('list_documents', {'claim_id': allowed})
                assert not docs.isError and contents(docs)['claim_id'] == allowed
                policies = await session.call_tool('get_candidate_policies', {'claim_id': allowed})
                assert not policies.isError and contents(policies)['claim_id'] == allowed
                if os.environ.get('EXPECT_NEGATIVE_MEMBER') == '1' and allowed == 1:
                    assert any(item['mem_id'] < 0 for item in contents(policies)['candidate_policies'])
                assert (await session.call_tool('get_document', {'claim_id': allowed, 'document_id': forbidden_doc_id})).isError
                assert (await session.call_tool('delete_document', {'claim_id': allowed, 'document_id': 11})).isError


async def get_document_ids(token, claim_id):
    async with httpx.AsyncClient(timeout=10, trust_env=False, headers={'Authorization': 'Bearer ' + token}) as client:
        async with streamable_http_client(BASE + '/mcp', http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool('list_documents', {'claim_id': claim_id})
                assert not result.isError
                return [doc['id'] for doc in contents(result)['documents']]


async def check():
    app_key = Path(os.environ['APP_KEY_FILE']).read_text().strip()
    headers = {'X-Claimdesk-App-Key': app_key}
    async with httpx.AsyncClient(base_url=BASE, timeout=10, trust_env=False) as client:
        payload = {'claim_id': 1, 'subject': 'synthetic-test-reviewer', 'user_expires_at': int(time.time()) + 60}
        assert (await client.post('/internal/assignments', json=payload)).status_code == 403
        assert (await client.post('/internal/assignments', headers={'X-Claimdesk-App-Key': 'wrong'}, json=payload)).status_code == 403
        invalid = {**payload, 'user_expires_at': int(time.time()) - 1}
        assert (await client.post('/internal/assignments', headers=headers, json=invalid)).status_code == 400
        a = await client.post('/internal/assignments', headers=headers, json=payload)
        b = await client.post('/internal/assignments', headers=headers, json={**payload, 'claim_id': 2})
        assert a.status_code == b.status_code == 200
        token_a, token_b = a.json()['token'], b.json()['token']
        request = {'jsonrpc':'2.0', 'id':1, 'method':'tools/list', 'params':{}}
        transport_headers = {'Accept':'application/json, text/event-stream'}
        assert (await client.post('/mcp', headers=transport_headers, json=request)).status_code == 401
        assert (await client.post('/mcp', headers={**transport_headers,'Authorization':'Bearer '+token_a+'x'}, json=request)).status_code == 401
        for url in ('http://claims:8001/claims/1','http://documents:8002/claims/1/documents',
                    'http://policies:8003/claims/1/members/20'):
            assert (await client.get(url)).status_code == 403
            assert (await client.get(url, headers={'Authorization': 'Bearer ' + token_a})).status_code == 403
        # Two simultaneously active assignments cannot be substituted for each other.
        docs_a, docs_b = await asyncio.gather(get_document_ids(token_a, 1), get_document_ids(token_b, 2))
        assert docs_a and docs_b
        await asyncio.gather(verify_claim(token_a, 1, 2, docs_b[0]), verify_claim(token_b, 2, 1, docs_a[0]))
        assert (await client.post('/internal/revoke', headers=headers, json={'token':token_a})).status_code == 200
        assert (await client.post('/mcp', headers={**transport_headers,'Authorization':'Bearer '+token_a}, json=request)).status_code == 401
        assert (await client.post('/internal/revoke', headers=headers, json={'token':token_b})).status_code == 200
        # A real assignment also stops authorizing access when its user session expires.
        expiring = await client.post('/internal/assignments', headers=headers,
                                     json={**payload, 'user_expires_at': int(time.time()) + 2})
        assert expiring.status_code == 200
        expired_token = expiring.json()['token']
        await asyncio.sleep(2.2)
        assert (await client.post('/mcp', headers={**transport_headers,'Authorization':'Bearer '+expired_token}, json=request)).status_code == 401
        # A mock's service key cannot impersonate a different mock service.
        other_service_key = Path(os.environ['DOCUMENTS_KEY_FILE']).read_text().strip()
        probe = {'grant':'invalid', 'claim_id':1, 'member_id':None}
        forged_headers = {'X-Claimdesk-Service':'claims', 'X-Claimdesk-Service-Key':other_service_key}
        assert (await client.post('/internal/authorize-read', headers=forged_headers, json=probe)).status_code == 403
    print('Claim assignment and mock isolation checks passed.')

if __name__ == '__main__':
    asyncio.run(check())
