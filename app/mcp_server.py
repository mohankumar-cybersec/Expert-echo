"""FastMCP server exposing approved, non-private expert knowledge with attribution and audit logging."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP

from app.db import (
    compute_area_gaps,
    get_approved_knowledge_record,
    get_db,
    log_audit,
    search_knowledge_records,
)
from app.llm import suggest_gap_questions

DISCLAIMER = (
    "Personal field experience from a named expert. Not an official procedure. "
    "Verify against site SOPs."
)

mcp = FastMCP(
    name="Expert Echo",
    instructions=(
        "Query approved, non-private operational field knowledge captured from named experts. "
        "Always surface contributor attribution, timestamps, classification, and the SOP disclaimer."
    ),
)


def _format_record_payload(row: dict[str, Any]) -> dict[str, Any]:
    """Shape a database knowledge_records+experts row into an attributed MCP result."""
    return {
        "record_id": row["id"],
        "area": row["area"],
        "equipment_or_process": row["equipment_or_process"],
        "situation": row["situation"],
        "symptoms": row["symptoms"],
        "expert_observations": row["expert_observations"],
        "decisions": row["decisions"],
        "troubleshooting": row["troubleshooting"],
        "lessons_learned": row["lessons_learned"],
        "scenario_tags": [
            t.strip() for t in str(row.get("scenario_tags", "")).split(",") if t.strip()
        ],
        "access": row["access"],
        "classification": row["classification"],
        "recorded_at": row["recorded_at"],
        "approved_at": row["approved_at"],
        "contributor": {
            "name": row["expert_name"],
            "role": row["expert_role"],
            "years_experience": row["expert_years_experience"],
            "organization": row["expert_organization"],
        },
        "disclaimer": DISCLAIMER,
    }


def _attribution_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return compact attribution metadata for a list of approved records."""
    return [
        {
            "record_id": row["id"],
            "equipment_or_process": row["equipment_or_process"],
            "classification": row["classification"],
            "recorded_at": row["recorded_at"],
            "approved_at": row["approved_at"],
            "contributor": {
                "name": row["expert_name"],
                "role": row["expert_role"],
                "years_experience": row["expert_years_experience"],
                "organization": row["expert_organization"],
            },
        }
        for row in rows
    ]


@mcp.tool()
def search_expert_knowledge(
    query: str,
    area: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Search approved, non-private expert knowledge records using FTS5 full-text search."""
    safe_limit = max(1, min(int(limit), 50))
    with get_db() as conn:
        rows = search_knowledge_records(
            conn,
            query=query,
            area=area,
            limit=safe_limit,
            approved_only=True,
        )
        results = [_format_record_payload(row) for row in rows]
        if rows:
            for row in rows:
                log_audit(
                    conn,
                    record_id=row["id"],
                    action=f"mcp:search_expert_knowledge query={query!r} area={area!r}",
                    actor="agent",
                )
        else:
            log_audit(
                conn,
                record_id=None,
                action=f"mcp:search_expert_knowledge query={query!r} area={area!r} (0 hits)",
                actor="agent",
            )

    return {
        "query": query,
        "area": area,
        "count": len(results),
        "results": results,
        "disclaimer": DISCLAIMER,
    }


@mcp.tool()
def get_knowledge_record(record_id: int) -> dict[str, Any]:
    """Retrieve a single approved, non-private knowledge record by ID with full attribution."""
    with get_db() as conn:
        row = get_approved_knowledge_record(conn, record_id)
        if row is not None:
            log_audit(
                conn,
                record_id=record_id,
                action="mcp:get_knowledge_record",
                actor="agent",
            )
            return {
                "found": True,
                "record": _format_record_payload(row),
                "disclaimer": DISCLAIMER,
            }

        exists = conn.execute(
            "SELECT 1 FROM knowledge_records WHERE id = ?",
            (record_id,),
        ).fetchone()
        log_audit(
            conn,
            record_id=record_id if exists else None,
            action=f"mcp:get_knowledge_record id={record_id} (blocked_or_missing)",
            actor="agent",
        )
        return {
            "found": False,
            "record_id": record_id,
            "error": (
                "Knowledge record not available. Only records with status='approved' "
                "and access!='private' are accessible."
            ),
            "disclaimer": DISCLAIMER,
        }


@mcp.tool()
def list_knowledge_gaps(area: str) -> dict[str, Any]:
    """List scenario coverage (covered/thin/missing) for an area using approved, non-private records."""
    with get_db() as conn:
        gap_report = compute_area_gaps(conn, area=area)
        log_audit(
            conn,
            record_id=None,
            action=f"mcp:list_knowledge_gaps area={area!r}",
            actor="agent",
        )

    return {
        "area": gap_report["area"],
        "summary": gap_report["summary"],
        "scenarios": gap_report["scenarios"],
        "supporting_records": _attribution_summary(gap_report["approved_records"]),
        "disclaimer": DISCLAIMER,
    }


@mcp.tool()
def suggest_interview_questions(
    area: str,
    scenario: str | None = None,
) -> dict[str, Any]:
    """Suggest targeted interview questions using Gemini to address missing or thin scenarios."""
    with get_db() as conn:
        gap_report = compute_area_gaps(conn, area=area)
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

        questions = suggest_gap_questions(
            area=area,
            gap_scenarios=target,
            scenario=scenario,
        )

        log_audit(
            conn,
            record_id=None,
            action=f"mcp:suggest_interview_questions area={area!r} scenario={scenario!r}",
            actor="agent",
        )

    return {
        "area": area,
        "scenario": scenario,
        "gap_summary": gap_report["summary"],
        "target_scenarios": [
            {"name": s["name"], "coverage_status": s["coverage_status"]}
            for s in target
        ],
        "suggested_questions": questions,
        "supporting_records": _attribution_summary(gap_report["approved_records"]),
        "disclaimer": DISCLAIMER,
    }
