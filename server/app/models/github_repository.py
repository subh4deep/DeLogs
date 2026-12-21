"""GitHubRepository ORM model (stores metadata only, never access tokens)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.project import Project


class GitHubRepository(TimestampMixin, Base):
    """Read-only GitHub repository connection linked to a DeLogs project."""

    __tablename__ = "github_repositories"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    owner: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    full_name: Mapped[str] = mapped_column(
        String(201),
        nullable=False,
    )
    default_branch: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    is_private: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    root_path: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    repo_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )
    last_commit_sha: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    project: Mapped["Project"] = relationship(back_populates="github_repository")
