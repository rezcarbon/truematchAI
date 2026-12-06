"""Phase 3 Workstream 4: DB-backed front-door sessions.

Creates front_door_sessions table to persist conversational state across process restarts.
Enables mid-conversation recovery and isolation of sessions by user.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "phase3_003_front_door_sessions"
down_revision = "phase3_002_tenant_pools"
branch_labels = None
depends_on = None


def upgrade():
    """Create front_door_sessions table."""

    op.create_table(
        "front_door_sessions",
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("stage", sa.String(50), nullable=False, server_default="intake"),
        sa.Column("brief", postgresql.JSON(), nullable=True),
        sa.Column("capability_profile", postgresql.JSON(), nullable=True),
        sa.Column("elicited_fields", postgresql.JSON(), nullable=False, server_default="[]"),
        sa.Column("pending_gap", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id", "user_id"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
    )

    op.create_index("ix_front_door_sessions_user_id", "front_door_sessions", ["user_id"])
    op.create_index("ix_front_door_sessions_created_at", "front_door_sessions", ["created_at"])


def downgrade():
    """Drop front_door_sessions table."""
    op.drop_index("ix_front_door_sessions_created_at", table_name="front_door_sessions")
    op.drop_index("ix_front_door_sessions_user_id", table_name="front_door_sessions")
    op.drop_table("front_door_sessions")
