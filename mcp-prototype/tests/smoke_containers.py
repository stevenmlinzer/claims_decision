"""Run inside the boundary container to check scoped MCP and mock access."""
import sys
sys.path.insert(0, '/app/tests')
from scoping_smoke import check
import asyncio

if __name__ == '__main__':
    asyncio.run(check())
