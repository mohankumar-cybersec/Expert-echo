"""Pydantic models and domain types for Expert Echo."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

Classification = Literal["personal_experience", "official_procedure", "verified"]
RecordStatus = Literal["draft", "approved", "rejected", "revoked"]
AccessLevel = Literal["private", "team", "organization"]


class ExpertBase(BaseModel):
    name: str
    role: str
    years_experience: int = Field(ge=0)
    organization: str


class Expert(ExpertBase):
    id: int


class TranscriptMessage(BaseModel):
    role: Literal["interviewer", "expert", "assistant", "user"]
    content: str


class InterviewBase(BaseModel):
    expert_id: int
    area: str
    transcript_json: str = "[]"
    status: str = "in_progress"


class Interview(InterviewBase):
    id: int
    created_at: str


class KnowledgeRecordDraft(BaseModel):
    """Structured record schema extracted by Gemini from an interview transcript."""

    area: str = Field(description="Operational area or domain, e.g. 'Water Treatment Plant'.")
    equipment_or_process: str = Field(
        description="Specific equipment, subsystem, or operational process discussed."
    )
    situation: str = Field(
        description="Operating context, trigger conditions, or scenario when this occurs."
    )
    symptoms: str = Field(
        description="Observable warning signs, sensor readings, sounds, visual cues, or anomalies."
    )
    expert_observations: str = Field(
        description="Tacit observations, heuristics, or subtle patterns noticed by the expert."
    )
    decisions: str = Field(
        description="Judgment calls, thresholds, or trade-offs the expert makes."
    )
    troubleshooting: str = Field(
        description="Concrete diagnostic and corrective steps taken in sequence."
    )
    lessons_learned: str = Field(
        description="Key takeaways, pitfalls to avoid, or rules of thumb for future operators."
    )
    scenario_tags: str = Field(
        description="Comma-separated lowercase snake_case or slug tags for matching scenarios."
    )
    classification: Classification = Field(
        default="personal_experience",
        description="One of 'personal_experience', 'official_procedure', or 'verified'.",
    )


class ExtractedRecordsPayload(BaseModel):
    """Wrapper schema for structured JSON extraction via Gemini."""

    records: list[KnowledgeRecordDraft] = Field(
        default_factory=list,
        description="List of distinct knowledge records extracted from the interview transcript.",
    )


class KnowledgeRecordCreate(KnowledgeRecordDraft):
    expert_id: int
    interview_id: int | None = None
    status: RecordStatus = "draft"
    access: AccessLevel = "team"
    recorded_at: str | None = None
    approved_at: str | None = None
    revoked_at: str | None = None


class KnowledgeRecord(KnowledgeRecordDraft):
    id: int
    expert_id: int
    interview_id: int | None = None
    status: RecordStatus
    access: AccessLevel
    recorded_at: str
    approved_at: str | None = None
    revoked_at: str | None = None


class AuditLogEntry(BaseModel):
    id: int
    record_id: int | None = None
    action: str
    actor: str
    timestamp: str


class ScenarioBase(BaseModel):
    area: str
    name: str
    description: str


class Scenario(ScenarioBase):
    id: int


class SuggestedQuestion(BaseModel):
    """Single interview question suggested by Gemini to close a knowledge gap."""

    scenario: str = Field(description="Target scenario name.")
    question: str = Field(description="Practical, scenario-based interview question.")
    focus_area: str = Field(
        description="What tacit knowledge this question aims to uncover (e.g. cues, thresholds, workarounds)."
    )


class SuggestedQuestionsPayload(BaseModel):
    """Structured list of gap-closing interview questions returned by Gemini."""

    questions: list[SuggestedQuestion] = Field(default_factory=list)


class ExpertCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    role: str = Field(min_length=1)
    years_experience: int = Field(ge=0)
    organization: str = Field(min_length=1)


class InterviewStartRequest(BaseModel):
    expert_id: int
    area: str = Field(min_length=1)
    scenario: str | None = None


class InterviewMessageRequest(BaseModel):
    answer: str = Field(min_length=1)


class KnowledgeRecordUpdateRequest(BaseModel):
    area: str = Field(min_length=1)
    equipment_or_process: str = Field(min_length=1)
    situation: str = Field(min_length=1)
    symptoms: str = Field(min_length=1)
    expert_observations: str = Field(min_length=1)
    decisions: str = Field(min_length=1)
    troubleshooting: str = Field(min_length=1)
    lessons_learned: str = Field(min_length=1)
    scenario_tags: str = ""
    classification: Classification = "personal_experience"
    access: AccessLevel = "team"


class SuggestQuestionsRequest(BaseModel):
    area: str = Field(min_length=1)
    scenario: str | None = None


class RetagPayload(BaseModel):
    """Structured scenario tag selection returned by Gemini."""

    scenario_tags: list[str] = Field(
        default_factory=list,
        description="One or more exact official scenario names from the provided list.",
    )
