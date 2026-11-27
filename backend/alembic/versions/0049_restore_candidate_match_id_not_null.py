"""Restore candidate_match_id NOT NULL constraint on hiring_outcomes table.

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-27 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Restore NOT NULL constraint on candidate_match_id
    op.alter_column(
        "hiring_outcomes",
        "candidate_match_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )


def downgrade() -> None:
    # Allow NULLs (reverse the constraint)
    op.alter_column(
        "hiring_outcomes",
        "candidate_match_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
