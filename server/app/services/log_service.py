"""Business logic for log ingestion and querying."""

import logging
import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.enums import LogLevel
from app.models.log_event import LogEvent
from app.models.project import Project
from app.schemas.log_event import (
    BatchFieldError,
    BatchItemError,
    BatchLogIngestResponse,
    LogEventCreate,
    LogEventListResponse,
    LogEventResponse,
    normalize_utc_timestamp,
)
from app.services.incident_detection_service import (
    process_log_for_incident,
    process_logs_for_incidents,
)

logger = logging.getLogger(__name__)


class ProjectNotFoundError(Exception):
    """Raised when a target project UUID does not exist."""


class InvalidTimeRangeError(Exception):
    """Raised when start_time is later than end_time."""


class DatabaseOperationError(Exception):
    """Raised when a database operation fails unexpectedly."""


def _ensure_project_exists(db: Session, project_id: uuid.UUID) -> None:
    """Verify that the referenced project exists before reading or writing logs."""
    stmt = select(Project.id).where(Project.id == project_id)
    if db.execute(stmt).scalar_one_or_none() is None:
        raise ProjectNotFoundError(f"Project '{project_id}' was not found.")


def _format_validation_errors(exc: ValidationError) -> list[BatchFieldError]:
    """Convert Pydantic ValidationError entries into concise API error details."""
    details: list[BatchFieldError] = []
    for err in exc.errors(include_url=False):
        loc_parts = [str(part) for part in err.get("loc", ())]
        field = ".".join(loc_parts) if loc_parts else "event"
        details.append(
            BatchFieldError(
                field=field,
                message=str(err.get("msg", "Invalid value.")),
            )
        )
    return details


def ingest_single_log(
    db: Session,
    project_id: uuid.UUID,
    payload: LogEventCreate,
) -> LogEvent:
    """Validate project ownership and persist a single log event."""
    try:
        _ensure_project_exists(db, project_id)

        log_event = LogEvent(
            id=uuid.uuid4(),
            project_id=project_id,
            level=payload.level,
            message=payload.message,
            source=payload.source,
            timestamp=payload.timestamp,
            event_metadata=payload.metadata,
        )
        db.add(log_event)
        process_log_for_incident(db, log_event)
        db.commit()
        db.refresh(log_event)
        return log_event
    except ProjectNotFoundError:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Single log ingestion failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to store log event.") from exc


def ingest_log_batch(
    db: Session,
    project_id: uuid.UUID,
    raw_events: list[Any],
) -> BatchLogIngestResponse:
    """Validate a batch of logs and persist all valid events in one transaction."""
    try:
        _ensure_project_exists(db, project_id)
    except SQLAlchemyError as exc:
        logger.warning("Project lookup failed during batch ingestion (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to verify project.") from exc

    records: list[LogEvent] = []
    item_errors: list[BatchItemError] = []

    for index, raw_event in enumerate(raw_events):
        try:
            validated = LogEventCreate.model_validate(raw_event)
        except ValidationError as exc:
            item_errors.append(
                BatchItemError(
                    index=index,
                    errors=_format_validation_errors(exc),
                )
            )
            continue

        records.append(
            LogEvent(
                id=uuid.uuid4(),
                project_id=project_id,
                level=validated.level,
                message=validated.message,
                source=validated.source,
                timestamp=validated.timestamp,
                event_metadata=validated.metadata,
            )
        )

    ingested_ids = [record.id for record in records]

    if records:
        try:
            db.add_all(records)
            process_logs_for_incidents(db, project_id, records)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Batch log ingestion failed (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to store log batch.") from exc

    return BatchLogIngestResponse(
        total_count=len(raw_events),
        accepted_count=len(records),
        rejected_count=len(item_errors),
        ingested_ids=ingested_ids,
        errors=item_errors,
    )


def list_project_logs(
    db: Session,
    project_id: uuid.UUID,
    *,
    level: LogLevel | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> LogEventListResponse:
    """Query project logs with optional filters, pagination, newest first."""
    normalized_start = normalize_utc_timestamp(start_time) if start_time else None
    normalized_end = normalize_utc_timestamp(end_time) if end_time else None

    if normalized_start and normalized_end and normalized_start > normalized_end:
        raise InvalidTimeRangeError("start_time must be earlier than or equal to end_time.")

    try:
        _ensure_project_exists(db, project_id)

        conditions = [LogEvent.project_id == project_id]
        if level is not None:
            conditions.append(LogEvent.level == level)
        if normalized_start is not None:
            conditions.append(LogEvent.timestamp >= normalized_start)
        if normalized_end is not None:
            conditions.append(LogEvent.timestamp <= normalized_end)

        count_stmt = select(func.count(LogEvent.id)).where(*conditions)
        total = int(db.execute(count_stmt).scalar_one())

        items_stmt = (
            select(LogEvent)
            .where(*conditions)
            .order_by(
                LogEvent.timestamp.desc(),
                LogEvent.created_at.desc(),
                LogEvent.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = db.execute(items_stmt).scalars().all()
    except ProjectNotFoundError:
        raise
    except SQLAlchemyError as exc:
        logger.warning("Log query failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to query log events.") from exc

    return LogEventListResponse(
        items=[LogEventResponse.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
