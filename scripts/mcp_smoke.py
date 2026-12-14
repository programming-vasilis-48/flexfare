"""Start `flexfare-mcp` over stdio like Claude does, list tools, call lookup_place.

    uv run python scripts/mcp_smoke.py [command ...]
"""

from __future__ import annotations

import sys

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def main(cmd: list[str]) -> None:
    params = StdioServerParameters(command=cmd[0], args=cmd[1:])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        info = await session.initialize()
        print("server:", info.server_info.name, info.server_info.version)
        tools = await session.list_tools()
        print("tools:", [t.name for t in tools.tools])
        result = await session.call_tool("lookup_place", {"text": "Tokyo", "limit": 3})
        print("structured:", result.structured_content)


if __name__ == "__main__":
    anyio.run(main, sys.argv[1:] or ["flexfare-mcp"])
