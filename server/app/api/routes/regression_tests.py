"""Regression test generation and human review API endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.models.enums import RegressionTestStatus
from app.schemas.log_event import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.schemas.regression_test import (
    RegressionTestGenerateRequest,
    RegressionTestGenerateResponse,
    RegressionTestListResponse,
    RegressionTestResponse,
    RegressionTestStatusUpdateRequest,
)
from app.services.incident_service import IncidentNotFoundError
from app.services.investigation_service import InvestigationNotFoundError
from app.services.llm import (
    LLMAuthenticationError,
    LLMNotConfiguredError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_context_service import InsufficientSourceContextError
from app.services.regression_test_service import (
    DuplicateRegressionTestError,
    InvalidRegressionTestTransitionError,
    RegressionTestGenerationService,
    RegressionTestNotFoundError,
)
from app.services.regression_test_validator import RegressionTestValidationError

router = APIRouter(
    prefix="/projects/{project_id}/incidents/{incident_id}/regression-tests",
    tags=["regression-tests"],
)


def _get_service() -> RegressionTestGenerationService:
    return RegressionTestGenerationService()


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc,
        (
            ProjectNotFoundError,
            IncidentNotFoundError,
            InvestigationNotFoundError,
            RegressionTestNotFoundError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (DuplicateRegressionTestError, InvalidRegressionTestTransitionError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (InsufficientSourceContextError, RegressionTestValidationError)):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )
    if isinstance(exc, LLMResponseFormatError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(
        exc,
        (
            LLMNotConfiguredError,
            LLMAuthenticationError,
            LLMRateLimitError,
            LLMUnavailableError,
            DatabaseOperationError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, LLMTimeoutError):
        return HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    raise exc


@router.post(
    "/generate",
    response_model=RegressionTestGenerateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate proposed regression tests from an investigation",
)
def generate_incident_regression_tests(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: RegressionTestGenerateRequest,
    db: Session = Depends(get_db_session),
) -> RegressionTestGenerateResponse:
    """Generate, validate, and persist proposed regression tests awaiting human review."""
    service = _get_service()
    try:
        records = service.generate_regression_tests(db, project_id, incident_id, payload)
    except Exception as exc:
        raise _map_error(exc) from exc

    return RegressionTestGenerateResponse(
        project_id=project_id,
        incident_id=incident_id,
        investigation_id=payload.investigation_id,
        language=payload.language,
        framework=payload.framework,
        generated_count=len(records),
        items=[RegressionTestResponse.model_validate(record) for record in records],
    )


@router.get(
    "",
    response_model=RegressionTestListResponse,
    summary="List generated regression tests for an incident",
)
def get_incident_regression_tests(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_status: RegressionTestStatus | None = Query(
        default=None,
        alias="status",
        description="Optional review status filter (GENERATED, APPROVED, REJECTED).",
    ),
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of tests to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of tests to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> RegressionTestListResponse:
    """List regression tests for an incident with optional status filter and pagination."""
    service = _get_service()
    try:
        return service.list_regression_tests(
            db,
            project_id,
            incident_id,
            status=test_status,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _map_error(exc) from exc


@router.get(
    "/{test_id}",
    response_model=RegressionTestResponse,
    summary="Get a single generated regression test",
)
def get_incident_regression_test(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> RegressionTestResponse:
    """Fetch one generated regression test validated against project and incident."""
    service = _get_service()
    try:
        record = service.get_regression_test(db, project_id, incident_id, test_id)
    except Exception as exc:
        raise _map_error(exc) from exc
    return RegressionTestResponse.model_validate(record)


@router.patch(
    "/{test_id}",
    response_model=RegressionTestResponse,
    summary="Approve or reject a generated regression test",
)
def review_incident_regression_test(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    payload: RegressionTestStatusUpdateRequest,
    db: Session = Depends(get_db_session),
) -> RegressionTestResponse:
    """Update review status to APPROVED or REJECTED (test code cannot be edited)."""
    service = _get_service()
    try:
        record = service.update_regression_test_status(
            db,
            project_id,
            incident_id,
            test_id,
            payload.status,
        )
    except Exception as exc:
        raise _map_error(exc) from exc
    return RegressionTestResponse.model_validate(record)
