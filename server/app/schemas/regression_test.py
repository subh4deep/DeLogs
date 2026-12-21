"""Pydantic schemas for AI regression test generation and human review."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import RegressionTestStatus, RegressionTestType

SUPPORTED_LANGUAGE_FRAMEWORKS: dict[str, frozenset[str]] = {
    "python": frozenset({"pytest"}),
    "javascript": frozenset({"jest"}),
    "typescript": frozenset({"jest"}),
}


class RegressionTestGenerateRequest(BaseModel):
    """Request payload for generating proposed regression tests."""

    model_config = ConfigDict(extra="forbid")

    investigation_id: uuid.UUID
    language: str = Field(..., min_length=1, max_length=32)
    framework: str = Field(..., min_length=1, max_length=32)
    max_test_cases: int = Field(default=3, ge=1, le=20)

    @field_validator("language", "framework")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Value must not be empty.")
        return cleaned


class GeneratedTestCase(BaseModel):
    """Strict schema for a single test case returned by the LLM provider."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=255)
    description: str = Field(..., min_length=1)
    language: str = Field(..., min_length=1, max_length=32)
    framework: str = Field(..., min_length=1, max_length=32)
    test_code: str = Field(..., min_length=1)
    target_file: str = Field(..., min_length=1, max_length=512)
    target_function: str | None = Field(default=None, max_length=255)
    test_type: RegressionTestType
    expected_behavior: str = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)
    related_log_evidence_ids: list[uuid.UUID] = Field(default_factory=list)
    related_source_file_paths: list[str] = Field(default_factory=list)

    @field_validator(
        "title",
        "description",
        "test_code",
        "target_file",
        "expected_behavior",
        "rationale",
    )
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be empty.")
        return stripped

    @field_validator("language", "framework")
    @classmethod
    def normalize_lang_fw(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("target_function")
    @classmethod
    def normalize_target_function(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("related_source_file_paths")
    @classmethod
    def clean_paths(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if isinstance(item, str) and item.strip()]


class GeneratedRegressionTestsPayload(BaseModel):
    """Top-level structured JSON response expected from the LLM."""

    model_config = ConfigDict(extra="forbid")

    test_cases: list[GeneratedTestCase] = Field(..., min_length=1)


class RegressionTestResponse(BaseModel):
    """Response schema representing a persisted proposed regression test."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID
    title: str
    description: str
    language: str
    framework: str
    test_code: str
    target_file: str
    target_function: str | None
    test_type: RegressionTestType
    expected_behavior: str
    rationale: str
    related_log_evidence_ids: list[uuid.UUID] = Field(default_factory=list)
    related_source_file_paths: list[str] = Field(default_factory=list)
    status: RegressionTestStatus
    created_at: datetime
    updated_at: datetime


class RegressionTestGenerateResponse(BaseModel):
    """Response payload returned after generating and persisting regression tests."""

    project_id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID
    language: str
    framework: str
    generated_count: int
    items: list[RegressionTestResponse]


class RegressionTestListResponse(BaseModel):
    """Paginated list of generated regression tests for an incident."""

    items: list[RegressionTestResponse]
    total: int
    limit: int
    offset: int


class RegressionTestStatusUpdateRequest(BaseModel):
    """Human reviewer status update (test code cannot be edited here)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[RegressionTestStatus.APPROVED, RegressionTestStatus.REJECTED]
