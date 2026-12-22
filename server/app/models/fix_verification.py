"""FixVerification ORM model storing deterministic, auditable verification reports."""

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Enum as SAEnum, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin
from app.models.enums import VerificationStatus


class FixVerification(CreatedAtMixin, Base):
    """Immutable historical record evaluating an isolated regression test execution."""

    __tablename__ = "fix_verifications"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(verification_details) = 'object'",
            name="verification_details_is_object",
        ),
        Index(
            "ix_fix_verifications_project_incident_created_at",
            "project_id",
            "incident_id",
            "created_at",
        ),
        Index(
            "ix_fix_verifications_execution_created_at",
            "test_execution_id",
            "created_at",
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
    regression_test_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("regression_tests.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    test_execution_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("test_executions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(
            VerificationStatus,
            name="verification_status",
            values_callable=lambda enum: [e.value for e in enum],
        ),
        index=True,
        nullable=False,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    verification_details: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
