"""RegressionTest ORM model storing AI-proposed regression tests for human review."""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.enums import RegressionTestStatus, RegressionTestType

if TYPE_CHECKING:
    from app.models.test_execution import TestExecution


class RegressionTest(TimestampMixin, Base):
    """Proposed regression test persisted in PostgreSQL awaiting human review."""

    __tablename__ = "regression_tests"
    __table_args__ = (
        CheckConstraint(
            "(language = 'python' AND framework = 'pytest') OR "
            "(language = 'javascript' AND framework = 'jest') OR "
            "(language = 'typescript' AND framework = 'jest')",
            name="supported_language_framework",
        ),
        Index(
            "ix_regression_tests_project_incident_created_at",
            "project_id",
            "incident_id",
            "created_at",
        ),
        Index("ix_regression_tests_incident_status", "incident_id", "status"),
        Index(
            "uq_regression_tests_investigation_title_lang_fw",
            "investigation_id",
            "title",
            "language",
            "framework",
            unique=True,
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
    incident_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(32), nullable=False)
    framework: Mapped[str] = mapped_column(String(32), nullable=False)
    test_code: Mapped[str] = mapped_column(Text, nullable=False)
    target_file: Mapped[str] = mapped_column(String(512), nullable=False)
    target_function: Mapped[str | None] = mapped_column(String(255), nullable=True)
    test_type: Mapped[RegressionTestType] = mapped_column(
        SAEnum(
            RegressionTestType,
            name="regression_test_type",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
    )
    expected_behavior: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    related_log_evidence_ids: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    related_source_file_paths: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    status: Mapped[RegressionTestStatus] = mapped_column(
        SAEnum(
            RegressionTestStatus,
            name="regression_test_status",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
        default=RegressionTestStatus.GENERATED,
        server_default=text("'GENERATED'"),
    )

    executions: Mapped[list["TestExecution"]] = relationship(
        back_populates="regression_test",
        cascade="all, delete-orphan",
    )
