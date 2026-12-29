"""Read mock sources under one short-lived, server-created claim assignment."""
import asyncio
import json
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class ScopedMockError(Exception):
    pass


def app_key():
    path = os.environ.get('MCP_APP_KEY_FILE', '')
    if not path:
        raise ScopedMockError('Mock service is not configured')
    key = Path(path).read_text(encoding='utf-8').strip()
    if len(key) < 40:
        raise ScopedMockError('Mock service is not configured')
    return key


async def tool_data(session, tool, claim_id):
    result = await session.call_tool(tool, {'claim_id': claim_id})
    if result.isError:
        raise ScopedMockError('Scoped mock request failed')
    if result.structuredContent is not None:
        return result.structuredContent
    if len(result.content) != 1 or getattr(result.content[0], 'type', None) != 'text':
        raise ScopedMockError('Unexpected scoped mock response')
    try:
        return json.loads(result.content[0].text)
    except (ValueError, TypeError):
        raise ScopedMockError('Unexpected scoped mock response') from None


async def scoped_review(claim_id, subject, user_expires_at):
    base = os.environ.get('MCP_BOUNDARY_URL', '').rstrip('/')
    if base != 'http://boundary:8000':
        raise ScopedMockError('Mock service is not configured')
    secret = app_key()
    token = None
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        try:
            response = await client.post(base + '/internal/assignments',
                headers={'X-Claimdesk-App-Key': secret},
                json={'claim_id': claim_id, 'subject': subject, 'user_expires_at': user_expires_at})
            response.raise_for_status()
            token = response.json()['token']
            if not isinstance(token, str) or len(token) < 32:
                raise ScopedMockError('Invalid claim assignment')
            async with httpx.AsyncClient(timeout=10.0, trust_env=False,
                                         headers={'Authorization': 'Bearer ' + token}) as mcp_http:
                async with streamable_http_client(base + '/mcp', http_client=mcp_http) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        claim = await tool_data(session, 'get_claim', claim_id)
                        documents = await tool_data(session, 'list_documents', claim_id)
                        policies = await tool_data(session, 'get_candidate_policies', claim_id)
                        return {'claim': claim, 'documents': documents, 'candidate_policies': policies}
        except Exception:
            raise ScopedMockError('Scoped mock service unavailable') from None
        finally:
            if token:
                async def revoke():
                    response = await client.post(base + '/internal/revoke',
                        headers={'X-Claimdesk-App-Key': secret}, json={'token': token})
                    response.raise_for_status()
                task = asyncio.create_task(revoke())
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task
                    raise
                except Exception:
                    # Do not return a successful review if its scope could not be revoked.
                    # The gateway independently expires the assignment after at most 120s.
                    raise ScopedMockError('Scoped mock service unavailable') from None
