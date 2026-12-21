"""Incident query and lifecycle management API endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.models.enums import IncidentSeverity, IncidentStatus
from app.schemas.incident import (
    IncidentListResponse,
    IncidentResponse,
    IncidentStatusUpdateRequest,
)
from app.schemas.log_event import (
    DEFAULT_PAGE_LIMIT,
    LogEventListResponse,
    MAX_PAGE_LIMIT,
)
from app.services.incident_service import (
    IncidentNotFoundError,
    get_project_incident,
    list_incident_logs,
    list_project_incidents,
    update_incident_status,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError

router = APIRouter(prefix="/projects/{project_id}/incidents", tags=["incidents"])


@router.get(
    "",
    response_model=IncidentListResponse,
    summary="List project incidents",
)
def get_project_incidents(
    project_id: uuid.UUID,
    incident_status: IncidentStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by incident status.",
    ),
    severity: IncidentSeverity | None = Query(
        default=None,
        description="Filter by incident severity.",
    ),
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of incidents to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of incidents to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> IncidentListResponse:
    """List detected incidents for a project, most recently active first."""
    try:
        return list_project_incidents(
            db,
            project_id,
            status=incident_status,
            severity=severity,
            limit=limit,
            offset=offset,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/{incident_id}",
    response_model=IncidentResponse,
    summary="Get incident details",
)
def get_incident_detail(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> IncidentResponse:
    """Return details for a single incident belonging to the project."""
    try:
        incident = get_project_incident(db, project_id, incident_id)
    except (ProjectNotFoundError, IncidentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return IncidentResponse.model_validate(incident)


@router.get(
    "/{incident_id}/logs",
    response_model=LogEventListResponse,
    summary="List logs associated with an incident",
)
def get_incident_logs(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of logs to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of logs to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> LogEventListResponse:
    """List log events linked to an incident, newest first."""
    try:
        return list_incident_logs(
            db,
            project_id,
            incident_id,
            limit=limit,
            offset=offset,
        )
    except (ProjectNotFoundError, IncidentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{incident_id}",
    response_model=IncidentResponse,
    summary="Update incident status",
)
def patch_incident_status(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentStatusUpdateRequest,
    db: Session = Depends(get_db_session),
) -> IncidentResponse:
    """Transition an incident's lifecycle status (OPEN, INVESTIGATING, RESOLVED)."""
    try:
        incident = update_incident_status(
            db,
            project_id,
            incident_id,
            payload.status,
        )
    except (ProjectNotFoundError, IncidentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return IncidentResponse.model_validate(incident)
