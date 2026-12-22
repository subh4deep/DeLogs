"""Project ORM model."""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.github_repository import GitHubRepository
    from app.models.incident import Incident
    from app.models.log_event import LogEvent
    from app.models.test_execution import TestExecution
    from app.models.user import User


class Project(TimestampMixin, Base):
    """Monitored service or application belonging to a user."""

    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    owner: Mapped["User"] = relationship(back_populates="projects")
    log_events: Mapped[list["LogEvent"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
    )
    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
    )
    github_repository: Mapped["GitHubRepository | None"] = relationship(
        back_populates="project",
        uselist=False,
        cascade="all, delete-orphan",
    )
    test_executions: Mapped[list["TestExecution"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
    )
