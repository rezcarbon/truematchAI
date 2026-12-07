"""Phase 6 Job 1: Session Transcript Storage.

Adds transcript column to front_door_sessions table for storing
conversational history (user messages and assistant responses).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "phase6_001_session_transcript"
down_revision = "phase5_002_outreach_templates"
branch_labels = None
depends_on = None


def upgrade():
    """Add transcript column to front_door_sessions."""
    op.add_column(
        "front_door_sessions",
        sa.Column(
            "transcript",
            postgresql.JSONB(none_as_null=True),
            nullable=True,
            server_default=None,
        )
    )


def downgrade():
    """Remove transcript column from front_door_sessions."""
    op.drop_column("front_door_sessions", "transcript")
