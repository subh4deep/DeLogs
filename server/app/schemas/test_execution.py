"""Pydantic schemas for isolated regression test execution records."""

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import TestExecutionStatus
from app.services.investigation_context_service import redact_secrets

MAX_EXECUTION_OUTPUT_CHARS = 4_000
MAX_EXECUTION_ERROR_CHARS = 300
_PUBLIC_INFRA_ERROR_MESSAGE = (
    "Sandbox runtime encountered an internal infrastructure error."
)

_DOCKER_INFRA_RE = re.compile(
    r"(?i)(?:docker\.sock|delogs-sandbox-|delogs-runner-|docker daemon|"
    r"cannot connect to the docker|npipe://|unix://|container\s+[0-9a-f]{12,})"
)
_SOCKET_URI_RE = re.compile(r"(?i)(?:npipe://[^\s'\",;)]*|unix://[^\s'\",;)]*|docker\.sock)")
_WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:[\\/][^\s'\",;)]*")
_LINUX_HOST_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_:])/(?:var|etc|home|root|usr|opt|tmp|proc|sys|run|mnt|srv|lib|bin|sbin)/[^\s'\",;)]*"
)


def sanitize_execution_output(value: str | None) -> str:
    """Redact secrets, sensitive paths, and socket URIs and bound execution output."""
    if not value:
        return ""
    sanitized = redact_secrets(value)
    sanitized = _SOCKET_URI_RE.sub("[REDACTED_INFRA]", sanitized)
    sanitized = _WINDOWS_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    sanitized = _LINUX_HOST_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    if len(sanitized) > MAX_EXECUTION_OUTPUT_CHARS:
        return sanitized[:MAX_EXECUTION_OUTPUT_CHARS] + "\n... [truncated]"
    return sanitized


def sanitize_execution_error(value: str | None) -> str | None:
    """Redact secrets, host paths, and Docker details from execution error messages."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if _DOCKER_INFRA_RE.search(stripped):
        return _PUBLIC_INFRA_ERROR_MESSAGE
    sanitized = redact_secrets(stripped)
    sanitized = _WINDOWS_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    sanitized = _LINUX_HOST_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    if len(sanitized) > MAX_EXECUTION_ERROR_CHARS:
        return sanitized[:MAX_EXECUTION_ERROR_CHARS].rstrip() + "..."
    return sanitized


class TestExecutionResponse(BaseModel):
    """Response schema representing a single isolated test execution attempt."""

    __test__ = False
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    regression_test_id: uuid.UUID
    project_id: uuid.UUID
    status: TestExecutionStatus
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime

    @field_validator("stdout", "stderr", mode="before")
    @classmethod
    def sanitize_output_fields(cls, value: str | None) -> str:
        return sanitize_execution_output(value)

    @field_validator("error_message", mode="before")
    @classmethod
    def sanitize_error_field(cls, value: str | None) -> str | None:
        return sanitize_execution_error(value)


class TestExecutionListResponse(BaseModel):
    """Paginated execution history for a regression test."""

    __test__ = False

    items: list[TestExecutionResponse]
    total: int
    limit: int
    offset: int
