"""Phase 6: tenant outreach kill switch.

Adds outreach_enabled to companies (default true). When false, the
outreach action handler blocks every send for that tenant
(binding rule #4 — previously a placeholder comment in the handler).
"""

from alembic import op
import sqlalchemy as sa

revision = "phase6_002_outreach_switch"
down_revision = "phase6_001_session_transcript"
branch_labels = None
depends_on = None


def upgrade():
    """Add the outreach kill-switch column, defaulting to enabled."""
    op.add_column(
        "companies",
        sa.Column(
            "outreach_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade():
    """Remove the outreach kill-switch column."""
    op.drop_column("companies", "outreach_enabled")
