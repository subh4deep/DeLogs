"""Pydantic schemas for log ingestion and querying."""

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import LogLevel

MAX_BATCH_SIZE = 1000
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 500


def normalize_utc_timestamp(value: datetime) -> datetime:
    """Ensure timestamps are timezone-aware and normalized to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class LogEventCreate(BaseModel):
    """Request schema for ingesting a single log event."""

    level: LogLevel
    message: str
    source: str | None = Field(default=None, max_length=255)
    timestamp: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def validate_non_empty_message(cls, value: str) -> str:
        """Reject empty or whitespace-only log messages."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("Log message must not be empty.")
        return stripped

    @field_validator("source")
    @classmethod
    def normalize_source(cls, value: str | None) -> str | None:
        """Convert blank source strings to None."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("timestamp")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        """Normalize incoming timestamps to timezone-aware UTC."""
        return normalize_utc_timestamp(value)


class LogEventResponse(BaseModel):
    """Response schema representing a stored log event."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    project_id: uuid.UUID
    incident_id: uuid.UUID | None = None
    level: LogLevel
    message: str
    source: str | None
    timestamp: datetime
    metadata: dict[str, Any] = Field(validation_alias="event_metadata")
    created_at: datetime


class LogBatchIngestRequest(BaseModel):
    """Request schema for batch log ingestion."""

    events: list[Any] = Field(..., min_length=1, max_length=MAX_BATCH_SIZE)


class BatchFieldError(BaseModel):
    """Single field validation error inside a batch item."""

    field: str
    message: str


class BatchItemError(BaseModel):
    """Validation errors for a rejected event within a batch."""

    index: int
    errors: list[BatchFieldError]


class BatchLogIngestResponse(BaseModel):
    """Summary response for a batch log ingestion request."""

    total_count: int
    accepted_count: int
    rejected_count: int
    ingested_ids: list[uuid.UUID]
    errors: list[BatchItemError]


class LogEventListResponse(BaseModel):
    """Paginated list of log events."""

    items: list[LogEventResponse]
    total: int
    limit: int
    offset: int
