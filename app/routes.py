"""FastAPI web page routes and REST API endpoints for Expert Echo."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.db import (
    compute_area_gaps,
    get_dashboard_data,
    get_db,
    get_scenarios_by_area,
    list_area_scenarios,
    list_areas,
    log_audit,
    normalize_scenario_tags,
    search_library_records,
    utc_now_iso,
)
from app.llm import extract_records, next_interview_question, suggest_gap_questions
from app.models import (
    ExpertCreateRequest,
    InterviewMessageRequest,
    InterviewStartRequest,
    KnowledgeRecordUpdateRequest,
    SuggestQuestionsRequest,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter()


def _initials(name: str) -> str:
    parts = [p for p in str(name or "").strip().split() if p]
    if not parts:
        return "EX"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _relative_time(iso_ts: str | None) -> str:
    if not iso_ts:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        secs = max(0, int(delta.total_seconds()))
        if secs < 60:
            return "just now"
        mins = secs // 60
        if mins < 60:
            return f"{mins} min ago"
        hours = mins // 60
        if hours < 24:
            return f"{hours} hr ago"
        days = hours // 24
        if days < 30:
            return f"{days} day{'s' if days != 1 else ''} ago"
        months = days // 30
        return f"{months} mo ago"
    except ValueError:
        return str(iso_ts)


def _classify_audit_entry(entry: dict[str, Any]) -> dict[str, Any]:
    action = str(entry.get("action") or "")
    actor = str(entry.get("actor") or "")
    is_agent = actor == "agent"
    tool_name = ""
    tool_detail = action

    if action.startswith("mcp:"):
        rest = action[4:].strip()
        parts = rest.split(None, 1)
        tool_name = parts[0] if parts else ""
        tool_detail = parts[1] if len(parts) > 1 else ""

    if is_agent:
        action_type = "agent"
    elif "approve" in action:
        action_type = "approve"
    elif "revoke" in action:
        action_type = "revoke"
    elif "restore" in action:
        action_type = "restore"
    elif "retag" in action:
        action_type = "retag"
    elif "reject" in action:
        action_type = "reject"
    elif "extract" in action:
        action_type = "extract"
    else:
        action_type = "edit"

    entry["is_agent"] = is_agent
    entry["action_type"] = action_type
    entry["tool_name"] = tool_name
    entry["tool_detail"] = tool_detail
    entry["relative_time"] = _relative_time(entry.get("timestamp"))
    return entry


def _friendly_gemini_error(exc: Exception) -> HTTPException:
    """Convert any Gemini API/network failure into a user-friendly HTTP 502 error."""
    msg = str(exc).strip() or "Unexpected Gemini API error."
    if "GEMINI_API_KEY" in msg:
        friendly = (
            "Gemini API key is missing or invalid. Please check GEMINI_API_KEY in your .env file."
        )
    else:
        friendly = f"Gemini AI service could not complete the request right now ({msg}). Please try again."
    return HTTPException(status_code=502, detail=friendly)


def _fetch_record_with_expert(conn: Any, record_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT
            kr.*,
            e.name AS expert_name,
            e.role AS expert_role,
            e.years_experience AS expert_years_experience,
            e.organization AS expert_organization
        FROM knowledge_records kr
        JOIN experts e ON e.id = kr.expert_id
        WHERE kr.id = ?
        """,
        (record_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Knowledge record {record_id} not found.")
    return dict(row)


# ---------------------------------------------------------------------------
# Web Pages (Jinja2 + Tailwind)
# ---------------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def dashboard_page(request: Request) -> HTMLResponse:
    with get_db() as conn:
        stats = get_dashboard_data(conn)
        expert_rows = conn.execute(
            """
            SELECT
                e.id, e.name, e.role, e.years_experience, e.organization,
                COUNT(CASE WHEN kr.status = 'approved' THEN 1 END) AS approved_count
            FROM experts e
            LEFT JOIN knowledge_records kr ON kr.expert_id = e.id
            GROUP BY e.id
            ORDER BY approved_count DESC, e.name ASC
            """
        ).fetchall()
        experts = []
        for row in expert_rows:
            exp = dict(row)
            exp["initials"] = _initials(exp["name"])
            experts.append(exp)
        for rec in stats["recent_approved"]:
            rec["expert_initials"] = _initials(rec.get("expert_name", ""))
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "active_page": "dashboard",
            "stats": stats,
            "experts": experts,
        },
    )


@router.get("/interview", response_class=HTMLResponse)
def interview_page(
    request: Request,
    area: str = Query(default=""),
    scenario: str = Query(default=""),
) -> HTMLResponse:
    with get_db() as conn:
        experts = [
            {**dict(r), "initials": _initials(r["name"])}
            for r in conn.execute(
                "SELECT id, name, role, years_experience, organization FROM experts ORDER BY name ASC"
            ).fetchall()
        ]
        areas = list_areas(conn)
    return templates.TemplateResponse(
        request=request,
        name="interview.html",
        context={
            "active_page": "interview",
            "experts": experts,
            "areas": areas,
            "prefill_area": area.strip() or (areas[0] if areas else "Water Treatment Plant"),
            "prefill_scenario": scenario.strip(),
        },
    )


@router.get("/review", response_class=HTMLResponse)
def review_page(request: Request) -> HTMLResponse:
    with get_db() as conn:
        draft_rows = conn.execute(
            """
            SELECT
                kr.*,
                e.name AS expert_name,
                e.role AS expert_role,
                e.years_experience AS expert_years_experience,
                e.organization AS expert_organization
            FROM knowledge_records kr
            JOIN experts e ON e.id = kr.expert_id
            WHERE kr.status = 'draft'
            ORDER BY kr.id DESC
            """
        ).fetchall()
        scenarios_by_area = get_scenarios_by_area(conn)
        drafts = []
        for r in draft_rows:
            rec = dict(r)
            rec["selected_tags_lower"] = [
                t.strip().lower()
                for t in str(rec.get("scenario_tags") or "").split(",")
                if t.strip()
            ]
            drafts.append(rec)
    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context={
            "active_page": "review",
            "drafts": drafts,
            "scenarios_by_area": scenarios_by_area,
        },
    )


@router.get("/library", response_class=HTMLResponse)
def library_page(
    request: Request,
    q: str = Query(default=""),
    area: str = Query(default=""),
) -> HTMLResponse:
    with get_db() as conn:
        areas = list_areas(conn)
        records = search_library_records(conn, query=q, area=area or None, limit=100)
        for rec in records:
            rec["expert_initials"] = _initials(rec.get("expert_name", ""))
    return templates.TemplateResponse(
        request=request,
        name="library.html",
        context={
            "active_page": "library",
            "records": records,
            "areas": areas,
            "q": q,
            "selected_area": area,
        },
    )


@router.get("/gaps", response_class=HTMLResponse)
def gaps_page(
    request: Request,
    area: str = Query(default=""),
) -> HTMLResponse:
    with get_db() as conn:
        areas = list_areas(conn)
        selected_area = area.strip() or (areas[0] if areas else "Water Treatment Plant")
        gap_report = compute_area_gaps(conn, selected_area)
    return templates.TemplateResponse(
        request=request,
        name="gaps.html",
        context={
            "active_page": "gaps",
            "areas": areas,
            "selected_area": selected_area,
            "gap_report": gap_report,
        },
    )


@router.get("/connect", response_class=HTMLResponse)
def connect_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="connect.html",
        context={"active_page": "connect"},
    )


@router.get("/audit", response_class=HTMLResponse)
def audit_page(
    request: Request,
    filter: str = Query(default="all"),
) -> HTMLResponse:
    normalized_filter = filter if filter in ("all", "agent", "expert") else "all"
    where_clause = ""
    if normalized_filter == "agent":
        where_clause = "WHERE a.actor = 'agent'"
    elif normalized_filter == "expert":
        where_clause = "WHERE a.actor != 'agent'"

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT
                a.id,
                a.record_id,
                a.action,
                a.actor,
                a.timestamp,
                kr.area AS record_area,
                kr.equipment_or_process AS record_equipment,
                kr.status AS record_status
            FROM audit_log a
            LEFT JOIN knowledge_records kr ON kr.id = a.record_id
            {where_clause}
            ORDER BY a.id DESC
            LIMIT 250
            """
        ).fetchall()
        entries = [_classify_audit_entry(dict(r)) for r in rows]

    # Group consecutive agent rows from the same tool call into one timeline item.
    grouped: list[dict[str, Any]] = []
    for entry in entries:
        prev = grouped[-1] if grouped else None
        if (
            entry["is_agent"]
            and prev is not None
            and prev["is_agent"]
            and prev["action"] == entry["action"]
            and str(prev.get("timestamp") or "")[:16] == str(entry.get("timestamp") or "")[:16]
        ):
            if entry.get("record_id") is not None:
                prev["record_ids"].append(entry["record_id"])
            continue
        entry["record_ids"] = [entry["record_id"]] if entry.get("record_id") is not None else []
        grouped.append(entry)
    for g in grouped:
        g["record_ids"] = sorted(set(g["record_ids"]))

    return templates.TemplateResponse(
        request=request,
        name="audit.html",
        context={
            "active_page": "audit",
            "entries": grouped,
            "active_filter": normalized_filter,
        },
    )


# ---------------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------------


@router.post("/api/experts")
def create_expert(payload: ExpertCreateRequest) -> dict[str, Any]:
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO experts (name, role, years_experience, organization)
            VALUES (?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.role.strip(),
                payload.years_experience,
                payload.organization.strip(),
            ),
        )
        expert_id = int(cur.lastrowid)
        row = conn.execute(
            "SELECT id, name, role, years_experience, organization FROM experts WHERE id = ?",
            (expert_id,),
        ).fetchone()
    return dict(row)


@router.post("/api/interviews")
def start_interview(payload: InterviewStartRequest) -> dict[str, Any]:
    area = payload.area.strip()
    scenario = (payload.scenario or "").strip()

    with get_db() as conn:
        expert = conn.execute(
            "SELECT id, name, role, years_experience, organization FROM experts WHERE id = ?",
            (payload.expert_id,),
        ).fetchone()
        if expert is None:
            raise HTTPException(status_code=404, detail=f"Expert {payload.expert_id} not found.")

    llm_area = f"{area} (Focus scenario: {scenario})" if scenario else area
    try:
        first_question = next_interview_question([], llm_area)
    except Exception as exc:
        raise _friendly_gemini_error(exc) from exc

    transcript = [{"role": "interviewer", "content": first_question}]
    created_at = utc_now_iso()

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO interviews (expert_id, area, transcript_json, status, created_at)
            VALUES (?, ?, ?, 'in_progress', ?)
            """,
            (payload.expert_id, area, json.dumps(transcript), created_at),
        )
        interview_id = int(cur.lastrowid)

    return {
        "id": interview_id,
        "expert_id": payload.expert_id,
        "expert": dict(expert),
        "area": area,
        "status": "in_progress",
        "transcript": transcript,
        "next_question": first_question,
    }


@router.post("/api/interviews/{interview_id}/message")
def send_interview_message(
    interview_id: int,
    payload: InterviewMessageRequest,
) -> dict[str, Any]:
    answer = payload.answer.strip()
    if not answer:
        raise HTTPException(status_code=400, detail="Answer cannot be empty.")

    with get_db() as conn:
        row = conn.execute(
            "SELECT id, expert_id, area, transcript_json, status FROM interviews WHERE id = ?",
            (interview_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Interview {interview_id} not found.")
        transcript = json.loads(row["transcript_json"] or "[]")
        area = row["area"]

    transcript_with_answer = [*transcript, {"role": "expert", "content": answer}]

    try:
        next_q = next_interview_question(transcript_with_answer, area)
    except Exception as exc:
        raise _friendly_gemini_error(exc) from exc

    updated_transcript = [
        *transcript_with_answer,
        {"role": "interviewer", "content": next_q},
    ]

    with get_db() as conn:
        conn.execute(
            "UPDATE interviews SET transcript_json = ? WHERE id = ?",
            (json.dumps(updated_transcript), interview_id),
        )

    return {
        "id": interview_id,
        "area": area,
        "transcript": updated_transcript,
        "next_question": next_q,
    }


@router.post("/api/interviews/{interview_id}/extract")
def extract_interview_knowledge(interview_id: int) -> dict[str, Any]:
    with get_db() as conn:
        interview = conn.execute(
            "SELECT id, expert_id, area, transcript_json, status FROM interviews WHERE id = ?",
            (interview_id,),
        ).fetchone()
        if interview is None:
            raise HTTPException(status_code=404, detail=f"Interview {interview_id} not found.")

        expert = conn.execute(
            "SELECT id, name, role, years_experience, organization FROM experts WHERE id = ?",
            (interview["expert_id"],),
        ).fetchone()
        if expert is None:
            raise HTTPException(status_code=404, detail="Interview expert not found.")

        transcript = json.loads(interview["transcript_json"] or "[]")
        area = interview["area"]
        expert_dict = dict(expert)
        scenario_names = list_area_scenarios(conn, area)

    expert_turns = [t for t in transcript if t.get("role") == "expert" and t.get("content", "").strip()]
    if not expert_turns:
        raise HTTPException(
            status_code=400,
            detail="Please submit at least one expert answer before extracting knowledge records.",
        )

    try:
        extracted = extract_records(
            transcript,
            expert_dict,
            area,
            scenario_names=scenario_names,
        )
    except Exception as exc:
        raise _friendly_gemini_error(exc) from exc

    if not extracted:
        raise HTTPException(
            status_code=422,
            detail="No structured knowledge records could be extracted yet. Try adding more specific details.",
        )

    now = utc_now_iso()
    created_ids: list[int] = []
    with get_db() as conn:
        for item in extracted:
            cur = conn.execute(
                """
                INSERT INTO knowledge_records (
                    expert_id, interview_id, area, equipment_or_process, situation,
                    symptoms, expert_observations, decisions, troubleshooting,
                    lessons_learned, scenario_tags, classification, status, access,
                    recorded_at, approved_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, NULL, NULL)
                """,
                (
                    expert_dict["id"],
                    interview_id,
                    item.get("area") or area,
                    item.get("equipment_or_process", ""),
                    item.get("situation", ""),
                    item.get("symptoms", ""),
                    item.get("expert_observations", ""),
                    item.get("decisions", ""),
                    item.get("troubleshooting", ""),
                    item.get("lessons_learned", ""),
                    item.get("scenario_tags", ""),
                    item.get("classification", "personal_experience"),
                    item.get("access", "team"),
                    now,
                ),
            )
            record_id = int(cur.lastrowid)
            created_ids.append(record_id)
            log_audit(
                conn,
                record_id=record_id,
                action="extract_draft",
                actor=expert_dict["name"],
                timestamp=now,
            )

        conn.execute(
            "UPDATE interviews SET status = 'completed' WHERE id = ?",
            (interview_id,),
        )

    return {
        "interview_id": interview_id,
        "count": len(created_ids),
        "record_ids": created_ids,
        "redirect": "/review",
    }


@router.get("/api/records")
def list_library_records_api(
    q: str = Query(default=""),
    area: str = Query(default=""),
) -> dict[str, Any]:
    with get_db() as conn:
        records = search_library_records(conn, query=q, area=area or None, limit=100)
    return {"count": len(records), "records": records}


def _apply_record_update(conn: Any, record_id: int, payload: KnowledgeRecordUpdateRequest) -> None:
    area = payload.area.strip()
    allowed_scenarios = list_area_scenarios(conn, area)
    normalized_tags = normalize_scenario_tags(payload.scenario_tags, allowed_scenarios)
    conn.execute(
        """
        UPDATE knowledge_records
        SET
            area = ?,
            equipment_or_process = ?,
            situation = ?,
            symptoms = ?,
            expert_observations = ?,
            decisions = ?,
            troubleshooting = ?,
            lessons_learned = ?,
            scenario_tags = ?,
            classification = ?,
            access = ?
        WHERE id = ?
        """,
        (
            area,
            payload.equipment_or_process.strip(),
            payload.situation.strip(),
            payload.symptoms.strip(),
            payload.expert_observations.strip(),
            payload.decisions.strip(),
            payload.troubleshooting.strip(),
            payload.lessons_learned.strip(),
            normalized_tags,
            payload.classification,
            payload.access,
            record_id,
        ),
    )


@router.put("/api/records/{record_id}")
def update_record(record_id: int, payload: KnowledgeRecordUpdateRequest) -> dict[str, Any]:
    with get_db() as conn:
        existing = _fetch_record_with_expert(conn, record_id)
        _apply_record_update(conn, record_id, payload)
        log_audit(
            conn,
            record_id=record_id,
            action="edit",
            actor=existing["expert_name"],
        )
        updated = _fetch_record_with_expert(conn, record_id)
    return updated


@router.post("/api/records/{record_id}/approve")
def approve_record(
    record_id: int,
    payload: KnowledgeRecordUpdateRequest | None = Body(default=None),
) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        existing = _fetch_record_with_expert(conn, record_id)
        if payload is not None:
            _apply_record_update(conn, record_id, payload)
        conn.execute(
            """
            UPDATE knowledge_records
            SET status = 'approved', approved_at = ?, revoked_at = NULL
            WHERE id = ?
            """,
            (now, record_id),
        )
        log_audit(
            conn,
            record_id=record_id,
            action="approve",
            actor=existing["expert_name"],
            timestamp=now,
        )
        updated = _fetch_record_with_expert(conn, record_id)
    return updated


@router.post("/api/records/{record_id}/reject")
def reject_record(record_id: int) -> dict[str, Any]:
    with get_db() as conn:
        existing = _fetch_record_with_expert(conn, record_id)
        conn.execute(
            "UPDATE knowledge_records SET status = 'rejected' WHERE id = ?",
            (record_id,),
        )
        log_audit(
            conn,
            record_id=record_id,
            action="reject",
            actor=existing["expert_name"],
        )
        updated = _fetch_record_with_expert(conn, record_id)
    return updated


@router.post("/api/records/{record_id}/revoke")
def revoke_record(record_id: int) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        existing = _fetch_record_with_expert(conn, record_id)
        conn.execute(
            """
            UPDATE knowledge_records
            SET status = 'revoked', revoked_at = ?
            WHERE id = ?
            """,
            (now, record_id),
        )
        log_audit(
            conn,
            record_id=record_id,
            action="revoke",
            actor=existing["expert_name"],
            timestamp=now,
        )
        updated = _fetch_record_with_expert(conn, record_id)
    return updated


@router.post("/api/records/{record_id}/restore")
def restore_record(record_id: int) -> dict[str, Any]:
    now = utc_now_iso()
    with get_db() as conn:
        existing = _fetch_record_with_expert(conn, record_id)
        conn.execute(
            """
            UPDATE knowledge_records
            SET status = 'approved',
                revoked_at = NULL,
                approved_at = COALESCE(approved_at, ?)
            WHERE id = ?
            """,
            (now, record_id),
        )
        log_audit(
            conn,
            record_id=record_id,
            action="restore",
            actor=existing["expert_name"],
            timestamp=now,
        )
        updated = _fetch_record_with_expert(conn, record_id)
    return updated


@router.post("/api/gaps/suggest-questions")
def suggest_questions_api(payload: SuggestQuestionsRequest) -> dict[str, Any]:
    area = payload.area.strip()
    scenario = (payload.scenario or "").strip() or None

    with get_db() as conn:
        gap_report = compute_area_gaps(conn, area)

    all_scenarios = gap_report["scenarios"]
    if scenario:
        target = [
            sc
            for sc in all_scenarios
            if scenario.lower() in sc["name"].lower()
            or scenario.lower() in sc["description"].lower()
        ]
        if not target:
            target = [
                {
                    "name": scenario,
                    "description": f"Operational scenario '{scenario}' in {area}.",
                    "coverage_status": "missing",
                }
            ]
    else:
        target = [
            sc for sc in all_scenarios if sc["coverage_status"] in ("missing", "thin")
        ]

    try:
        questions = suggest_gap_questions(area=area, gap_scenarios=target, scenario=scenario)
    except Exception as exc:
        raise _friendly_gemini_error(exc) from exc

    return {
        "area": area,
        "scenario": scenario,
        "questions": questions,
    }
