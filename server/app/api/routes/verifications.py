"""API endpoints for deterministic fix verification reports."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.log_event import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.schemas.verification import FixVerificationListResponse, FixVerificationResponse
from app.services.fix_verification_service import (
    FixVerificationNotFoundError,
    FixVerificationService,
)
from app.services.incident_service import IncidentNotFoundError
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_service import RegressionTestNotFoundError
from app.services.test_execution_service import (
    TestExecutionNotFoundError,
    TestNotApprovedError,
)

router = APIRouter(
    prefix="/projects/{project_id}/incidents/{incident_id}",
    tags=["verifications"],
)


def _get_service() -> FixVerificationService:
    return FixVerificationService()


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc,
        (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestNotFoundError,
            TestExecutionNotFoundError,
            FixVerificationNotFoundError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, TestNotApprovedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, DatabaseOperationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    raise exc


@router.post(
    "/regression-tests/{test_id}/executions/{execution_id}/verify",
    response_model=FixVerificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Verify an isolated execution of an APPROVED regression test",
)
def verify_test_execution(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    execution_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> FixVerificationResponse:
    """Create a deterministic, immutable verification report for an execution."""
    service = _get_service()
    try:
        record = service.verify_execution(
            db,
            project_id,
            incident_id,
            test_id,
            execution_id,
        )
    except Exception as exc:
        raise _map_error(exc) from exc
    return FixVerificationResponse.model_validate(record)


@router.get(
    "/verifications",
    response_model=FixVerificationListResponse,
    summary="List verification history for an incident",
)
def list_incident_verifications(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of verification records to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of verification records to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> FixVerificationListResponse:
    """Return paginated verification reports for an incident, newest first."""
    service = _get_service()
    try:
        return service.list_verifications(
            db,
            project_id,
            incident_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _map_error(exc) from exc


@router.get(
    "/verifications/{verification_id}",
    response_model=FixVerificationResponse,
    summary="Get a single fix verification report",
)
def get_incident_verification(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    verification_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> FixVerificationResponse:
    """Return one verification report validated against project and incident."""
    service = _get_service()
    try:
        record = service.get_verification(db, project_id, incident_id, verification_id)
    except Exception as exc:
        raise _map_error(exc) from exc
    return FixVerificationResponse.model_validate(record)
