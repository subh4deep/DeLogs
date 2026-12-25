"""Pydantic schemas for end-to-end human-gated incident workflow orchestration."""

import uuid
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import IncidentStatus
from app.schemas.github import GitHubRepositoryResponse
from app.schemas.incident import IncidentResponse
from app.schemas.investigation import InvestigationResponse
from app.schemas.regression_test import (
    RegressionTestResponse,
    SUPPORTED_LANGUAGE_FRAMEWORKS,
)
from app.schemas.test_execution import TestExecutionResponse
from app.schemas.verification import FixVerificationResponse


class WorkflowStage(str, Enum):
    """Derived end-to-end workflow stage (separate from IncidentStatus)."""

    DETECTED = "DETECTED"
    INVESTIGATED = "INVESTIGATED"
    AWAITING_TEST_APPROVAL = "AWAITING_TEST_APPROVAL"
    READY_FOR_EXECUTION = "READY_FOR_EXECUTION"
    EXECUTED = "EXECUTED"
    VERIFIED = "VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"
    INCONCLUSIVE = "INCONCLUSIVE"


class WorkflowTestGenerationStatus(str, Enum):
    """Outcome of the optional regression test generation step in prepare workflow."""

    NOT_REQUESTED = "NOT_REQUESTED"
    GENERATED = "GENERATED"
    SKIPPED_NO_SOURCE_CONTEXT = "SKIPPED_NO_SOURCE_CONTEXT"
    FAILED = "FAILED"


class WorkflowStepError(BaseModel):
    """Sanitized failure detail captured for a non-completed workflow step."""

    model_config = ConfigDict(extra="forbid")

    step: str = Field(..., min_length=1, max_length=64)
    code: str = Field(..., min_length=1, max_length=64)
    message: str = Field(..., min_length=1)


class WorkflowRegressionTestCounts(BaseModel):
    """Summary counts of regression tests grouped by human review status."""

    model_config = ConfigDict(extra="forbid")

    total: int = Field(..., ge=0)
    generated: int = Field(..., ge=0)
    approved: int = Field(..., ge=0)
    rejected: int = Field(..., ge=0)


class WorkflowPrepareRequest(BaseModel):
    """Request payload for Phase A orchestration (stops at human approval gate)."""

    model_config = ConfigDict(extra="forbid")

    generate_tests: bool = False
    reuse_latest_investigation: bool = True
    language: str | None = Field(default=None, max_length=32)
    framework: str | None = Field(default=None, max_length=32)
    max_test_cases: int = Field(default=3, ge=1, le=20)

    @field_validator("language", "framework")
    @classmethod
    def normalize_optional_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None

    @model_validator(mode="after")
    def validate_language_framework_pair(self) -> "WorkflowPrepareRequest":
        if self.generate_tests:
            if not self.language or not self.framework:
                raise ValueError(
                    "Both 'language' and 'framework' are required when generate_tests is True."
                )
        elif (self.language is None) != (self.framework is None):
            raise ValueError(
                "Provide both 'language' and 'framework', or omit both."
            )

        if self.language is not None and self.framework is not None:
            allowed = SUPPORTED_LANGUAGE_FRAMEWORKS.get(self.language)
            if allowed is None or self.framework not in allowed:
                raise ValueError(
                    f"Unsupported language/framework combination: "
                    f"'{self.language}' / '{self.framework}'. "
                    "Supported pairs are python/pytest, javascript/jest, and typescript/jest."
                )
        return self


class WorkflowPrepareResponse(BaseModel):
    """Response payload for Phase A workflow orchestration."""

    stage_reached: WorkflowStage
    investigation: InvestigationResponse
    investigation_reused: bool
    test_generation_status: WorkflowTestGenerationStatus
    generated_tests: list[RegressionTestResponse] = Field(default_factory=list)
    step_errors: list[WorkflowStepError] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class WorkflowVerifyApprovedRequest(BaseModel):
    """Request payload for Phase B execution and verification of an APPROVED test."""

    model_config = ConfigDict(extra="forbid")

    regression_test_id: uuid.UUID


class WorkflowVerifyApprovedResponse(BaseModel):
    """Response payload for Phase B execution and deterministic verification."""

    stage_reached: WorkflowStage
    execution: TestExecutionResponse
    verification: FixVerificationResponse | None = None
    step_errors: list[WorkflowStepError] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


class WorkflowStatusResponse(BaseModel):
    """Consolidated read-only workflow snapshot for a single incident."""

    incident: IncidentResponse
    incident_status: IncidentStatus
    workflow_stage: WorkflowStage
    github_repository: GitHubRepositoryResponse | None = None
    linked_log_count: int = Field(..., ge=0)
    investigation_count: int = Field(..., ge=0)
    latest_investigation: InvestigationResponse | None = None
    regression_test_counts: WorkflowRegressionTestCounts
    execution_count: int = Field(..., ge=0)
    latest_execution: TestExecutionResponse | None = None
    verification_count: int = Field(..., ge=0)
    latest_verification: FixVerificationResponse | None = None
    allowed_next_actions: list[str] = Field(default_factory=list)
