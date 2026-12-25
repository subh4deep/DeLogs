"""End-to-end human-gated incident workflow API endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.workflow import (
    WorkflowPrepareRequest,
    WorkflowPrepareResponse,
    WorkflowStatusResponse,
    WorkflowTestGenerationStatus,
    WorkflowVerifyApprovedRequest,
    WorkflowVerifyApprovedResponse,
)
from app.services.incident_service import IncidentNotFoundError
from app.services.investigation_service import InvestigationValidationError
from app.services.llm import (
    LLMAuthenticationError,
    LLMNotConfiguredError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_service import RegressionTestNotFoundError
from app.services.regression_test_validator import RegressionTestValidationError
from app.services.sandbox import SandboxUnavailableError, UnsupportedRuntimeError
from app.services.test_execution_service import (
    PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
    PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
    SandboxUnavailableWithExecutionError,
    TestNotApprovedError,
    UnsupportedRuntimeWithExecutionError,
)
from app.services.workflow_service import IncidentWorkflowService

router = APIRouter(
    prefix="/projects/{project_id}/incidents/{incident_id}/workflow",
    tags=["workflow"],
)


def _get_service() -> IncidentWorkflowService:
    return IncidentWorkflowService()


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc,
        (ProjectNotFoundError, IncidentNotFoundError, RegressionTestNotFoundError),
    ):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, TestNotApprovedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, UnsupportedRuntimeError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
        )
    if isinstance(exc, (InvestigationValidationError, RegressionTestValidationError)):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )
    if isinstance(exc, LLMResponseFormatError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, SandboxUnavailableError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
        )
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


@router.get(
    "",
    response_model=WorkflowStatusResponse,
    summary="Get consolidated read-only workflow status for an incident",
)
def get_incident_workflow_status(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> WorkflowStatusResponse:
    """Return persisted workflow snapshot, derived stage, and allowed next actions."""
    service = _get_service()
    try:
        return service.get_workflow_status(db, project_id, incident_id)
    except Exception as exc:
        raise _map_error(exc) from exc


@router.post(
    "/prepare",
    response_model=WorkflowPrepareResponse,
    responses={
        status.HTTP_200_OK: {
            "model": WorkflowPrepareResponse,
            "description": "Investigation reused or partial preparation result.",
        },
        status.HTTP_201_CREATED: {
            "model": WorkflowPrepareResponse,
            "description": "New investigation and/or proposed regression tests persisted.",
        },
    },
    summary="Prepare an incident up to the human regression-test approval gate",
)
def prepare_incident_workflow(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: WorkflowPrepareRequest,
    db: Session = Depends(get_db_session),
) -> JSONResponse:
    """Reuse or create an investigation, and optionally generate proposed regression tests.

    Never approves tests, executes sandbox containers, or resolves incidents.
    Partial results (missing source context or test-generation failures after
    persisting/reusing an investigation) return HTTP 200 with step_errors.
    """
    service = _get_service()
    try:
        result = service.prepare_incident_workflow(db, project_id, incident_id, payload)
    except Exception as exc:
        raise _map_error(exc) from exc

    is_partial = result.test_generation_status in (
        WorkflowTestGenerationStatus.SKIPPED_NO_SOURCE_CONTEXT,
        WorkflowTestGenerationStatus.FAILED,
    )
    created_anything = (not result.investigation_reused) or (
        result.test_generation_status == WorkflowTestGenerationStatus.GENERATED
    )
    http_status = (
        status.HTTP_201_CREATED
        if created_anything and not is_partial
        else status.HTTP_200_OK
    )
    return JSONResponse(status_code=http_status, content=result.model_dump(mode="json"))


@router.post(
    "/verify-approved",
    response_model=WorkflowVerifyApprovedResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": WorkflowVerifyApprovedResponse,
            "description": (
                "Unsupported runtime after persisting an ERROR execution record "
                "(or with execution_id if reload failed)."
            ),
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": WorkflowVerifyApprovedResponse,
            "description": (
                "Sandbox or verification failure after persisting an execution record; "
                "includes persisted execution (and verification if created)."
            ),
        },
    },
    summary="Execute an APPROVED regression test and run deterministic verification",
)
def verify_approved_regression_test(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: WorkflowVerifyApprovedRequest,
    db: Session = Depends(get_db_session),
) -> JSONResponse:
    """Run an APPROVED test in the isolated sandbox and persist verification report.

    Never invokes the sandbox for GENERATED or REJECTED tests, never retries Docker,
    and never resolves incidents automatically.
    """
    service = _get_service()
    try:
        result = service.run_approved_test_workflow(db, project_id, incident_id, payload)
    except SandboxUnavailableWithExecutionError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
                "execution_id": str(exc.execution_id),
            },
        )
    except UnsupportedRuntimeWithExecutionError as exc:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "detail": PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
                "execution_id": str(exc.execution_id),
            },
        )
    except Exception as exc:
        raise _map_error(exc) from exc

    if result.step_errors:
        if all(err.code == "UNSUPPORTED_RUNTIME" for err in result.step_errors):
            http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
        else:
            http_status = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        http_status = status.HTTP_201_CREATED
    return JSONResponse(status_code=http_status, content=result.model_dump(mode="json"))
