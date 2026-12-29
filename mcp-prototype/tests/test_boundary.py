"""Opt-in integration test against isolated test containers, never a real model."""
import asyncio
import os
import pytest
from scoping_smoke import check

@pytest.mark.skipif(os.environ.get('MCP_INTEGRATION_TEST') != '1', reason='Requires isolated scoped mock containers')
def test_mcp_boundaries():
    asyncio.run(check())
