"""Stdio MCP server entrypoint for local MCP clients (e.g. Claude Desktop, Cursor)."""

from __future__ import annotations

from app.db import init_db
from app.mcp_server import mcp


def main() -> None:
    init_db()
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
