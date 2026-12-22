"""TestExecution ORM model storing isolated sandbox execution history."""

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
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin
from app.models.enums import TestExecutionStatus

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.regression_test import RegressionTest


class TestExecution(CreatedAtMixin, Base):
    """Immutable-history record for a single isolated regression test run."""

    __test__ = False
    __tablename__ = "test_executions"
    __table_args__ = (
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="duration_ms_non_negative",
        ),
        CheckConstraint(
            "completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at",
            name="completed_at_gte_started_at",
        ),
        Index(
            "ix_test_executions_test_created_at",
            "regression_test_id",
            "created_at",
        ),
        Index(
            "ix_test_executions_project_status",
            "project_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    regression_test_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("regression_tests.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[TestExecutionStatus] = mapped_column(
        SAEnum(
            TestExecutionStatus,
            name="test_execution_status",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
        default=TestExecutionStatus.QUEUED,
        server_default=text("'QUEUED'"),
    )
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stdout: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    stderr: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    regression_test: Mapped["RegressionTest"] = relationship(back_populates="executions")
    project: Mapped["Project"] = relationship(back_populates="test_executions")
