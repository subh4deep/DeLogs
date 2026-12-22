"""add jsonb object check to fix verifications

Revision ID: 663969af21c9
Revises: df8aad16fba3
Create Date: 2026-12-23 00:05:15.923920

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '663969af21c9'
down_revision: str | Sequence[str] | None = 'df8aad16fba3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply migration changes."""
    op.create_check_constraint(
        "verification_details_is_object",
        "fix_verifications",
        "jsonb_typeof(verification_details) = 'object'",
    )


def downgrade() -> None:
    """Revert migration changes."""
    op.drop_constraint(
        "verification_details_is_object",
        "fix_verifications",
        type_="check",
    )
