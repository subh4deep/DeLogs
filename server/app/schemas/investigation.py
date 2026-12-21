"""Pydantic schemas for AI incident investigation inputs and outputs."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InvestigationEvidenceItem(BaseModel):
    """Supporting evidence item referencing an actual log event in context."""

    log_event_id: uuid.UUID
    explanation: str
    relevant_excerpt: str

    @field_validator("explanation", "relevant_excerpt")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be empty.")
        return stripped


class InvestigationOutput(BaseModel):
    """Structured analysis returned by an LLM provider and validated before storage."""

    summary: str
    root_cause: str
    suggested_fix: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    evidence: list[InvestigationEvidenceItem] = Field(default_factory=list)
    alternative_causes: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("summary", "root_cause", "suggested_fix")
    @classmethod
    def validate_non_empty_section(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be empty.")
        return stripped

    @field_validator("alternative_causes", "limitations")
    @classmethod
    def clean_string_list(cls, items: list[str]) -> list[str]:
        return [item.strip() for item in items if isinstance(item, str) and item.strip()]


class InvestigationResponse(BaseModel):
    """Response schema representing a persisted incident investigation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    summary: str | None
    root_cause: str | None
    suggested_fix: str | None
    confidence_score: float | None
    evidence: list[InvestigationEvidenceItem] = Field(default_factory=list)
    alternative_causes: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    provider: str | None = None
    model_name: str | None = None
    created_at: datetime


class InvestigationListResponse(BaseModel):
    """Paginated list of investigations for an incident."""

    items: list[InvestigationResponse]
    total: int
    limit: int
    offset: int
