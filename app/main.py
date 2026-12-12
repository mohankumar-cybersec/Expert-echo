"""FastAPI entrypoint for Expert Echo."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI

from app.db import get_db, init_db

load_dotenv()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure the SQLite schema and FTS5 index exist on startup."""
    init_db()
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


@app.get("/")
def root() -> dict[str, str]:
    """Placeholder root endpoint until the web UI is built."""
    return {
        "app": "Expert Echo",
        "status": "backend initialized",
        "docs": "/docs",
    }


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=True)
