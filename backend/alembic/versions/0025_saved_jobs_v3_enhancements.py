"""RETIRED: Saved jobs v3.0 enhancements - intentional no-op

Revision ID: 0025
Revises: 0024
Create Date: 2026-07-08 00:00:00.000000

INTENTIONAL NO-OP REVISION (Recorded 2026-11-27)
========================================================
This revision is retained for chain integrity only. The v3.0 enhancements it was
named for (is_pinned, is_visible) were never implemented in the SQLAlchemy models.
The SavedJob model in the codebase does not declare these fields. Therefore, this
migration has no meaningful upgrade or downgrade operations. It remains in the chain
to preserve the commit history of migrations that depend on it (0026, 0027).

Building the actual v3.0 features (resume-version diffing/pinning, saved-job lists,
timeline stage durations) requires a separate product specification and feature work.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: v3.0 enhancements were never implemented in models."""
    pass


def downgrade() -> None:
    """No-op: v3.0 enhancements were never implemented in models."""
    pass
