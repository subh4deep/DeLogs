"""Log ingestion and query API endpoints."""

from collections.abc import Generator
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.enums import LogLevel
from app.schemas.log_event import (
    BatchLogIngestResponse,
    DEFAULT_PAGE_LIMIT,
    LogBatchIngestRequest,
    LogEventCreate,
    LogEventListResponse,
    LogEventResponse,
    MAX_PAGE_LIMIT,
)
from app.services.log_service import (
    DatabaseOperationError,
    InvalidTimeRangeError,
    ProjectNotFoundError,
    ingest_log_batch,
    ingest_single_log,
    list_project_logs,
)

router = APIRouter(prefix="/projects/{project_id}/logs", tags=["logs"])


def _get_db_session() -> Generator[Session, None, None]:
    """Wrap get_db() so an unconfigured database returns HTTP 503 cleanly."""
    try:
        gen = get_db()
        session = next(gen)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        ) from exc

    try:
        yield session
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


@router.post(
    "",
    response_model=LogEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a single log event",
)
def create_log_event(
    project_id: uuid.UUID,
    payload: LogEventCreate,
    db: Session = Depends(_get_db_session),
) -> LogEventResponse:
    """Validate and persist a single log event for a project."""
    try:
        log_event = ingest_single_log(db, project_id, payload)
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

    return LogEventResponse.model_validate(log_event)


@router.post(
    "/batch",
    response_model=BatchLogIngestResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_207_MULTI_STATUS: {
            "model": BatchLogIngestResponse,
            "description": "Batch partially ingested; some events failed validation.",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": BatchLogIngestResponse,
            "description": "All events in the batch failed validation.",
        },
    },
    summary="Ingest a batch of log events",
)
def create_log_events_batch(
    project_id: uuid.UUID,
    payload: LogBatchIngestRequest,
    db: Session = Depends(_get_db_session),
) -> BatchLogIngestResponse | JSONResponse:
    """Validate all events and persist valid entries in a single transaction."""
    try:
        result = ingest_log_batch(db, project_id, payload.events)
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

    if result.accepted_count == 0:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=result.model_dump(mode="json"),
        )
    if result.rejected_count > 0:
        return JSONResponse(
            status_code=status.HTTP_207_MULTI_STATUS,
            content=result.model_dump(mode="json"),
        )
    return result


@router.get(
    "",
    response_model=LogEventListResponse,
    summary="List project log events",
)
def get_project_logs(
    project_id: uuid.UUID,
    level: LogLevel | None = Query(default=None, description="Filter by log level."),
    start_time: datetime | None = Query(
        default=None,
        description="Inclusive lower bound for event timestamp (ISO 8601).",
    ),
    end_time: datetime | None = Query(
        default=None,
        description="Inclusive upper bound for event timestamp (ISO 8601).",
    ),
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
    db: Session = Depends(_get_db_session),
) -> LogEventListResponse:
    """Retrieve stored logs for a project ordered newest first."""
    try:
        return list_project_logs(
            db,
            project_id,
            level=level,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
            offset=offset,
        )
    except InvalidTimeRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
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
