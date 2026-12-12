"""FastAPI entrypoint for Expert Echo with web UI, REST API, and FastMCP at /mcp."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI

from app.db import get_db, init_db
from app.mcp_server import mcp
from app.routes import router as web_router

load_dotenv()

mcp_app = mcp.http_app(path="/", transport="streamable-http")


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    """Initialize SQLite schema and manage FastMCP streamable-HTTP session lifespan."""
    init_db()
    # Auto-seed demo data on a fresh server (e.g. a new cloud deploy).
    with get_db() as conn:
        has_experts = conn.execute("SELECT COUNT(*) FROM experts").fetchone()[0] > 0
    if not has_experts:
        from app.seed import seed_database

        seed_database()
    async with mcp_app.lifespan(fastapi_app):
        yield


app = FastAPI(
    title="Expert Echo",
    description="Capture undocumented expert knowledge via AI interviews with approval and MCP attribution.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health_check() -> dict[str, object]:
    """Verify database connectivity and return basic record counts."""
    with get_db() as conn:
        approved_count = conn.execute(
            "SELECT COUNT(*) FROM knowledge_records WHERE status = 'approved'"
        ).fetchone()[0]
    return {"status": "ok", "approved_records": approved_count}


app.include_router(web_router)
app.mount("/mcp", mcp_app)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=True)
