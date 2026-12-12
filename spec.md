# Expert Echo — SPEC (Track 02: Tools for AI Agents + Human+Tech)
Goal: capture undocumented expert knowledge via AI interviews, let experts approve/revoke it,
and expose ONLY approved knowledge to other AI agents through an MCP server, with attribution.

## Stack
Python 3.11, FastAPI, FastMCP (mounted at /mcp, streamable HTTP), SQLite (FTS5 search),
Gemini API (google-genai SDK, key in .env GEMINI_API_KEY), Jinja2 templates + Tailwind CDN.
One process: `uvicorn app.main:app`. Port from env PORT (default 8000).

## Data model (SQLite)
experts(id, name, role, years_experience, organization)
interviews(id, expert_id, area, transcript_json, status, created_at)
knowledge_records(id, expert_id, interview_id, area, equipment_or_process, situation,
  symptoms, expert_observations, decisions, troubleshooting, lessons_learned,
  scenario_tags (comma list), classification ['personal_experience','official_procedure','verified'],
  status ['draft','approved','rejected','revoked'], access ['private','team','organization'],
  recorded_at, approved_at, revoked_at)
audit_log(id, record_id, action, actor, timestamp)   # every approve/revoke/edit/agent access
scenarios(id, area, name, description)  # checklist used for gap detection

## Web pages
/            dashboard: counts, recent records, coverage summary
/interview   chat: pick expert + area; Gemini asks scenario-based questions with follow-ups
/review      expert sees draft records extracted from interview; edit, approve, reject, set access
/library     approved records; button to REVOKE (writes audit_log)
/gaps        per area: scenario coverage (covered/thin/missing) + Gemini-suggested interview questions
/audit       audit log including which agent queries returned which records

## MCP tools (only status='approved' AND access!='private')
search_expert_knowledge(query:str, area:str|None, limit:int=5)
get_knowledge_record(record_id:int)
list_knowledge_gaps(area:str)
suggest_interview_questions(area:str, scenario:str|None)
Every result includes: contributor name+role+years, recorded_at, approved_at, classification,
and disclaimer "Personal field experience from a named expert. Not an official procedure.
Verify against site SOPs." Every call is written to audit_log with actor='agent'.

## Seed data
Area "Water Treatment Plant": 3 fictional experts, 10 approved records (pump vibration,
chlorine dosing drift, filter backwash, monsoon turbidity spike, etc.), 12 scenarios
(incl. night-shift failure, emergency shutdown, power outage — left UNCOVERED to show gaps).