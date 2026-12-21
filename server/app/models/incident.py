"""Incident ORM model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.enums import IncidentSeverity, IncidentStatus

if TYPE_CHECKING:
    from app.models.investigation import Investigation
    from app.models.log_event import LogEvent
    from app.models.project import Project


class Incident(TimestampMixin, Base):
    """Grouped production incident tracked within a project."""

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("occurrence_count >= 1", name="occurrence_count_positive"),
        CheckConstraint("last_seen >= first_seen", name="last_seen_gte_first_seen"),
        Index("ix_incidents_project_status_severity", "project_id", "status", "severity"),
        Index(
            "ix_incidents_project_fingerprint_status_last_seen",
            "project_id",
            "fingerprint",
            "status",
            "last_seen",
        ),
        Index(
            "uq_incidents_active_project_fingerprint_first_seen",
            "project_id",
            "fingerprint",
            "first_seen",
            unique=True,
            postgresql_where=text("status IN ('OPEN', 'INVESTIGATING')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    fingerprint: Mapped[str] = mapped_column(
        String(64),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    status: Mapped[IncidentStatus] = mapped_column(
        SAEnum(
            IncidentStatus,
            name="incident_status",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
        default=IncidentStatus.OPEN,
        server_default=text("'OPEN'"),
    )
    severity: Mapped[IncidentSeverity] = mapped_column(
        SAEnum(
            IncidentSeverity,
            name="incident_severity",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
    )
    first_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
    )
    occurrence_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )

    project: Mapped["Project"] = relationship(back_populates="incidents")
    log_events: Mapped[list["LogEvent"]] = relationship(back_populates="incident")
    investigations: Mapped[list["Investigation"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
    )
