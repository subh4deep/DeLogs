"""Pydantic schemas for isolated regression test execution records."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import TestExecutionStatus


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


class TestExecutionListResponse(BaseModel):
    """Paginated execution history for a regression test."""

    __test__ = False

    items: list[TestExecutionResponse]
    total: int
    limit: int
    offset: int
