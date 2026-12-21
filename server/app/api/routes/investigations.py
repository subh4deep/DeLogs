"""AI Incident Investigation API endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.investigation import InvestigationListResponse, InvestigationResponse
from app.schemas.log_event import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.services.incident_service import IncidentNotFoundError
from app.services.investigation_service import (
    InvestigationNotFoundError,
    InvestigationValidationError,
    create_investigation,
    get_incident_investigation,
    list_incident_investigations,
)
from app.services.llm import (
    LLMAuthenticationError,
    LLMNotConfiguredError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError

router = APIRouter(
    prefix="/projects/{project_id}/incidents/{incident_id}/investigations",
    tags=["investigations"],
)


@router.post(
    "",
    response_model=InvestigationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Trigger an AI investigation for an incident",
)
def trigger_investigation(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> InvestigationResponse:
    """Analyze an incident and its logs using the configured LLM provider."""
    try:
        investigation = create_investigation(db, project_id, incident_id)
    except (ProjectNotFoundError, IncidentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvestigationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except LLMResponseFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except (
        LLMNotConfiguredError,
        LLMAuthenticationError,
        LLMRateLimitError,
        LLMUnavailableError,
        DatabaseOperationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc

    return InvestigationResponse.model_validate(investigation)


@router.get(
    "",
    response_model=InvestigationListResponse,
    summary="List investigations for an incident",
)
def get_incident_investigations(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of investigations to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of investigations to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> InvestigationListResponse:
    """Return investigation history for an incident, newest first."""
    try:
        return list_incident_investigations(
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


@router.get(
    "/{investigation_id}",
    response_model=InvestigationResponse,
    summary="Get a single investigation",
)
def get_investigation_detail(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    investigation_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> InvestigationResponse:
    """Return one investigation verified to belong to the incident and project."""
    try:
        investigation = get_incident_investigation(
            db,
            project_id,
            incident_id,
            investigation_id,
        )
    except (ProjectNotFoundError, IncidentNotFoundError, InvestigationNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return InvestigationResponse.model_validate(investigation)
