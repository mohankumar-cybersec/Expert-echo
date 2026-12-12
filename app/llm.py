"""Gemini LLM helpers for scenario-based interviews and structured knowledge extraction."""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

from app.models import ExtractedRecordsPayload, SuggestedQuestionsPayload

load_dotenv()

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
VALID_CLASSIFICATIONS = {"personal_experience", "official_procedure", "verified"}


def _get_client() -> genai.Client:
    """Create a google-genai client using GEMINI_API_KEY from the environment."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it to your .env file or environment."
        )
    return genai.Client(api_key=api_key)


def _format_transcript(transcript: Any) -> str:
    """Normalize a transcript (list of turns, JSON string, or raw text) into readable text."""
    if not transcript:
        return "(No conversation yet — start the interview.)"

    if isinstance(transcript, str):
        stripped = transcript.strip()
        if not stripped:
            return "(No conversation yet — start the interview.)"
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                transcript = parsed
            else:
                return stripped
        except json.JSONDecodeError:
            return stripped

    if isinstance(transcript, list):
        lines: list[str] = []
        for turn in transcript:
            if isinstance(turn, dict):
                role = str(turn.get("role", "speaker")).strip()
                content = str(turn.get("content", "")).strip()
            else:
                role = str(getattr(turn, "role", "speaker")).strip()
                content = str(getattr(turn, "content", "")).strip()
            if content:
                lines.append(f"{role.upper()}: {content}")
        return "\n".join(lines) if lines else "(No conversation yet — start the interview.)"

    return str(transcript)


def _format_expert(expert: Any) -> tuple[str, int | None]:
    """Return a human-readable expert summary and optional expert_id."""
    if expert is None:
        return "Unnamed Domain Expert", None

    if isinstance(expert, int):
        return f"Expert ID {expert}", expert

    if isinstance(expert, str):
        return expert, None

    if isinstance(expert, dict):
        expert_id = expert.get("id")
        name = expert.get("name", "Domain Expert")
        role = expert.get("role", "")
        years = expert.get("years_experience")
        org = expert.get("organization", "")
    else:
        expert_id = getattr(expert, "id", None)
        name = getattr(expert, "name", "Domain Expert")
        role = getattr(expert, "role", "")
        years = getattr(expert, "years_experience", None)
        org = getattr(expert, "organization", "")

    details = [part for part in [role, f"{years} yrs exp" if years is not None else "", org] if part]
    summary = f"{name} ({', '.join(details)})" if details else str(name)
    return summary, expert_id


def next_interview_question(transcript: Any, area: str) -> str:
    """Generate the next scenario-based interview question or follow-up for an expert."""
    client = _get_client()
    formatted_transcript = _format_transcript(transcript)

    system_instruction = (
        "You are an experienced technical knowledge-capture interviewer conducting a "
        "structured conversation to preserve undocumented operational know-how.\n"
        "Guidelines:\n"
        "- Ask ONE clear, focused, scenario-based question at a time.\n"
        "- If the transcript is empty, open with a concrete real-world scenario question "
        "relevant to the operational area.\n"
        "- If the expert has already answered, ask a targeted follow-up that draws out "
        "tacit sensory cues (sounds, smells, gauge behavior), decision thresholds, exact "
        "troubleshooting sequence, safety trade-offs, and lessons learned.\n"
        "- Keep the tone respectful, practical, and concise (2-4 sentences max). "
        "Output only the next question."
    )

    prompt = (
        f"Operational Area: {area}\n\n"
        f"Interview Transcript So Far:\n{formatted_transcript}\n\n"
        "Provide the single best next interview question to ask the expert."
    )

    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.4,
        ),
    )

    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty interview question.")
    return text


def extract_records(transcript: Any, expert: Any, area: str) -> list[dict[str, Any]]:
    """Extract structured knowledge_records JSON matching the SQLite schema."""
    client = _get_client()
    formatted_transcript = _format_transcript(transcript)
    expert_summary, expert_id = _format_expert(expert)

    system_instruction = (
        "You extract structured, reusable operational knowledge records from an interview "
        "transcript with a domain expert.\n"
        "Rules:\n"
        "- Produce one distinct record per distinct equipment/process scenario covered.\n"
        "- Stay strictly faithful to what the expert actually said; do not invent steps, "
        "readings, or SOP citations.\n"
        "- Use concise, actionable technical language for every field.\n"
        "- Format scenario_tags as a comma-separated list of lowercase snake_case tags "
        "(e.g. 'pump_vibration, bearing_wear, cavitation').\n"
        "- Set classification to 'personal_experience' unless the expert explicitly cites "
        "a formal SOP ('official_procedure') or a peer/lab-verified standard ('verified')."
    )

    prompt = (
        f"Operational Area: {area}\n"
        f"Expert: {expert_summary}\n\n"
        f"Interview Transcript:\n{formatted_transcript}\n\n"
        "Extract all distinct knowledge records matching the required JSON schema."
    )

    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=ExtractedRecordsPayload,
            temperature=0.1,
        ),
    )

    raw_text = (response.text or "").strip()
    if not raw_text:
        return []

    parsed = ExtractedRecordsPayload.model_validate_json(raw_text)
    results: list[dict[str, Any]] = []
    for item in parsed.records:
        record_dict = item.model_dump()
        record_dict["area"] = record_dict.get("area") or area
        if record_dict.get("classification") not in VALID_CLASSIFICATIONS:
            record_dict["classification"] = "personal_experience"
        record_dict["status"] = "draft"
        record_dict["access"] = "team"
        if expert_id is not None:
            record_dict["expert_id"] = expert_id
        results.append(record_dict)

    return results


def suggest_gap_questions(
    area: str,
    gap_scenarios: list[dict[str, Any]],
    scenario: str | None = None,
) -> list[dict[str, str]]:
    """Generate targeted interview questions via Gemini to close missing/thin scenario gaps."""
    client = _get_client()

    if scenario:
        scenario_block = f"Focused Scenario: {scenario}\n"
    else:
        scenario_block = ""

    if gap_scenarios:
        lines = [
            f"- {item['name']} ({item['coverage_status']}): {item['description']}"
            for item in gap_scenarios
        ]
        gaps_text = "\n".join(lines)
    else:
        gaps_text = f"- {scenario or 'General operational edge cases in ' + area}"

    system_instruction = (
        "You design high-signal, scenario-based interview questions to capture "
        "undocumented expert operational knowledge.\n"
        "Guidelines:\n"
        "- Focus on missing or thin scenarios in the operational area.\n"
        "- Ask practical, concrete questions that draw out sensory cues, decision "
        "thresholds, manual overrides, failure cascades, and safety trade-offs.\n"
        "- Generate 3 to 5 distinct questions."
    )

    prompt = (
        f"Operational Area: {area}\n"
        f"{scenario_block}\n"
        f"Scenarios needing coverage:\n{gaps_text}\n\n"
        "Generate targeted interview questions matching the required JSON schema."
    )

    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=SuggestedQuestionsPayload,
            temperature=0.4,
        ),
    )

    raw_text = (response.text or "").strip()
    if not raw_text:
        return []

    parsed = SuggestedQuestionsPayload.model_validate_json(raw_text)
    return [q.model_dump() for q in parsed.questions]
