"""Pydantic schemas for incident listing, details, and status updates."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import IncidentSeverity, IncidentStatus


class IncidentResponse(BaseModel):
    """Response schema representing a detected incident."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    fingerprint: str
    title: str
    description: str | None
    status: IncidentStatus
    severity: IncidentSeverity
    first_seen: datetime
    last_seen: datetime
    occurrence_count: int
    created_at: datetime
    updated_at: datetime


class IncidentListResponse(BaseModel):
    """Paginated list of incidents for a project."""

    items: list[IncidentResponse]
    total: int
    limit: int
    offset: int


class IncidentStatusUpdateRequest(BaseModel):
    """Request schema for changing an incident's lifecycle status."""

    status: IncidentStatus
