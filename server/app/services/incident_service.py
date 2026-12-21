"""Business logic for querying and updating detected incidents."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.enums import IncidentSeverity, IncidentStatus
from app.models.incident import Incident
from app.models.log_event import LogEvent
from app.models.project import Project
from app.schemas.incident import IncidentListResponse, IncidentResponse
from app.schemas.log_event import LogEventListResponse, LogEventResponse
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError

logger = logging.getLogger(__name__)


class IncidentNotFoundError(Exception):
    """Raised when an incident UUID does not exist within the requested project."""


def _ensure_project_exists(db: Session, project_id: uuid.UUID) -> None:
    stmt = select(Project.id).where(Project.id == project_id)
    if db.execute(stmt).scalar_one_or_none() is None:
        raise ProjectNotFoundError(f"Project '{project_id}' was not found.")


def _get_project_incident_or_raise(
    db: Session,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
) -> Incident:
    _ensure_project_exists(db, project_id)
    stmt = select(Incident).where(
        Incident.id == incident_id,
        Incident.project_id == project_id,
    )
    incident = db.execute(stmt).scalar_one_or_none()
    if incident is None:
        raise IncidentNotFoundError(
            f"Incident '{incident_id}' was not found in project '{project_id}'."
        )
    return incident


def list_project_incidents(
    db: Session,
    project_id: uuid.UUID,
    *,
    status: IncidentStatus | None = None,
    severity: IncidentSeverity | None = None,
    limit: int = 50,
    offset: int = 0,
) -> IncidentListResponse:
    """List incidents for a project with optional filters, most recently active first."""
    try:
        _ensure_project_exists(db, project_id)

        conditions = [Incident.project_id == project_id]
        if status is not None:
            conditions.append(Incident.status == status)
        if severity is not None:
            conditions.append(Incident.severity == severity)

        count_stmt = select(func.count(Incident.id)).where(*conditions)
        total = int(db.execute(count_stmt).scalar_one())

        items_stmt = (
            select(Incident)
            .where(*conditions)
            .order_by(
                Incident.last_seen.desc(),
                Incident.updated_at.desc(),
                Incident.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = db.execute(items_stmt).scalars().all()
    except ProjectNotFoundError:
        raise
    except SQLAlchemyError as exc:
        logger.warning("Incident list query failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to query incidents.") from exc

    return IncidentListResponse(
        items=[IncidentResponse.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_project_incident(
    db: Session,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
) -> Incident:
    """Fetch a single incident belonging to the requested project."""
    try:
        return _get_project_incident_or_raise(db, project_id, incident_id)
    except (ProjectNotFoundError, IncidentNotFoundError):
        raise
    except SQLAlchemyError as exc:
        logger.warning("Incident detail query failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to fetch incident.") from exc


def list_incident_logs(
    db: Session,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> LogEventListResponse:
    """List log events associated with a project incident, newest first."""
    try:
        _get_project_incident_or_raise(db, project_id, incident_id)

        conditions = [
            LogEvent.project_id == project_id,
            LogEvent.incident_id == incident_id,
        ]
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
    except (ProjectNotFoundError, IncidentNotFoundError):
        raise
    except SQLAlchemyError as exc:
        logger.warning("Incident logs query failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to query incident logs.") from exc

    return LogEventListResponse(
        items=[LogEventResponse.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def update_incident_status(
    db: Session,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    new_status: IncidentStatus,
) -> Incident:
    """Update an incident's lifecycle status within the requested project."""
    try:
        incident = _get_project_incident_or_raise(db, project_id, incident_id)
        incident.status = new_status
        incident.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(incident)
        return incident
    except (ProjectNotFoundError, IncidentNotFoundError):
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Incident status update failed (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to update incident status.") from exc
