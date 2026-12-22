"""Pydantic schemas for deterministic fix verification reports."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import TestExecutionStatus, VerificationStatus


class VerificationEvidence(BaseModel):
    """Sanitized execution and investigation facts backing a verification decision."""

    model_config = ConfigDict(extra="forbid")

    execution_status: TestExecutionStatus
    exit_code: int | None
    duration_ms: int | None
    stdout_excerpt: str
    stderr_excerpt: str
    error_message: str | None
    language: str
    framework: str
    target_file: str
    target_function: str | None
    related_log_evidence_count: int = Field(..., ge=0)
    related_source_file_count: int = Field(..., ge=0)
    investigation_confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)


class VerificationDetails(BaseModel):
    """Structured JSONB payload describing verification scope, evidence, and limits."""

    model_config = ConfigDict(extra="forbid")

    scope_statement: str
    production_verified: Literal[False] = False
    execution_status: TestExecutionStatus
    evidence: VerificationEvidence
    limitations: list[str] = Field(default_factory=list)


class FixVerificationResponse(BaseModel):
    """Response schema representing a persisted fix verification record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    incident_id: uuid.UUID
    investigation_id: uuid.UUID
    regression_test_id: uuid.UUID
    test_execution_id: uuid.UUID
    status: VerificationStatus
    summary: str
    verification_details: VerificationDetails
    created_at: datetime


class FixVerificationListResponse(BaseModel):
    """Paginated verification history for an incident."""

    items: list[FixVerificationResponse]
    total: int
    limit: int
    offset: int
