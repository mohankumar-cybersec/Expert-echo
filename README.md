# Expert Echo

Capture undocumented operational knowledge from domain experts via AI-guided interviews, let experts review/approve/revoke records, and expose **only approved** knowledge with full attribution.

## Project Structure

```text
Expert-echo/
├── app/
│   ├── __init__.py
│   ├── db.py        # SQLite schema, FTS5 virtual table + triggers, search & audit helpers
│   ├── llm.py       # Gemini (google-genai) interview questioning & JSON extraction
│   ├── main.py      # FastAPI application entrypoint (mounts FastMCP at /mcp)
│   ├── mcp_server.py # FastMCP tool definitions & attribution/audit enforcement
│   ├── mcp_stdio.py # Stdio MCP entrypoint for local MCP clients
│   ├── models.py    # Pydantic models and structured extraction schemas
│   └── seed.py      # Demo seed script ("Water Treatment Plant")
├── .env.example
├── .gitignore
├── requirements.txt
├── spec.md
└── README.md
```

## How to Run

1. **Create and activate a virtual environment (Python 3.11 recommended)**

   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**

   Copy `.env.example` to `.env` and set your Gemini API key:

   ```bash
   cp .env.example .env
   ```

   Edit `.env`:
   - `GEMINI_API_KEY`: your Google Gemini API key
   - `GEMINI_MODEL`: defaults to `gemini-3.5-flash-lite`
   - `DATABASE_PATH`: defaults to `expert_echo.db`
   - `PORT`: defaults to `8000`

4. **Initialize and seed the database**

   ```bash
   python -m app.seed
   ```

   To wipe and re-seed from scratch:

   ```bash
   python -m app.seed --reset
   ```

5. **Run the FastAPI server**

   ```bash
   uvicorn app.main:app --reload
   ```

   Or using the `PORT` from `.env`:

   ```bash
   python -m app.main
   ```

   Health check: `http://localhost:8000/health` (API docs at `http://localhost:8000/docs`).

## MCP Server

The 4 MCP tools (`search_expert_knowledge`, `get_knowledge_record`, `list_knowledge_gaps`, `suggest_interview_questions`) only expose records with `status='approved'` and `access!='private'`, include contributor attribution + SOP disclaimer, and log every call to `audit_log` with `actor='agent'`.

- **Streamable HTTP (mounted on FastAPI):**
  Start `uvicorn app.main:app` and point MCP clients to `http://localhost:8000/mcp`.
- **Stdio (for local MCP clients):**
  ```bash
  python -m app.mcp_stdio
  ```
