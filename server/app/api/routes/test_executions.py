"""API endpoints for isolated execution of APPROVED regression tests."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.log_event import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.schemas.test_execution import TestExecutionListResponse, TestExecutionResponse
from app.services.incident_service import IncidentNotFoundError
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_service import RegressionTestNotFoundError
from app.services.sandbox import SandboxUnavailableError, UnsupportedRuntimeError
from app.services.test_execution_service import (
    PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
    PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
    TestExecutionNotFoundError,
    TestExecutionService,
    TestNotApprovedError,
)

router = APIRouter(
    prefix="/projects/{project_id}/incidents/{incident_id}/regression-tests/{test_id}",
    tags=["test-executions"],
)


def _get_service() -> TestExecutionService:
    return TestExecutionService()


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc,
        (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestNotFoundError,
            TestExecutionNotFoundError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, TestNotApprovedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, UnsupportedRuntimeError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
        )
    if isinstance(exc, SandboxUnavailableError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
        )
    if isinstance(exc, DatabaseOperationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    raise exc


@router.post(
    "/execute",
    response_model=TestExecutionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute an APPROVED regression test in an isolated Docker sandbox",
)
def execute_regression_test(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> TestExecutionResponse:
    """Trigger a new isolated execution record for an APPROVED regression test.

    Accepts no user-supplied commands, images, mounts, env vars, or Docker flags.
    """
    service = _get_service()
    try:
        execution = service.execute_approved_test(db, project_id, incident_id, test_id)
    except Exception as exc:
        raise _map_error(exc) from exc
    return TestExecutionResponse.model_validate(execution)


@router.get(
    "/executions",
    response_model=TestExecutionListResponse,
    summary="List execution history for a regression test",
)
def list_regression_test_executions(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    limit: int = Query(
        default=DEFAULT_PAGE_LIMIT,
        ge=1,
        le=MAX_PAGE_LIMIT,
        description="Maximum number of executions to return.",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of executions to skip for pagination.",
    ),
    db: Session = Depends(get_db_session),
) -> TestExecutionListResponse:
    """Return paginated execution history newest first."""
    service = _get_service()
    try:
        return service.list_executions(
            db,
            project_id,
            incident_id,
            test_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _map_error(exc) from exc


@router.get(
    "/executions/{execution_id}",
    response_model=TestExecutionResponse,
    summary="Get a single regression test execution record",
)
def get_regression_test_execution(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    test_id: uuid.UUID,
    execution_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> TestExecutionResponse:
    """Fetch one execution record validated against project, incident, and test."""
    service = _get_service()
    try:
        record = service.get_execution(db, project_id, incident_id, test_id, execution_id)
    except Exception as exc:
        raise _map_error(exc) from exc
    return TestExecutionResponse.model_validate(record)
