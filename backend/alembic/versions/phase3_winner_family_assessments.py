"""Phase 3 Workstream 1: Add winner_family_assessments table for outcome calibration.

Records family-level scores from winner signal computation for each candidate,
enabling predictiveness analysis and decision weight calibration.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "phase3_001_outcome_calibration"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade():
    """Create winner_family_assessments table."""

    op.create_table(
        "winner_family_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, primary_key=True),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("position_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ranking_id", postgresql.UUID(as_uuid=True), nullable=True),
        # Family-level scores (each family is a decision criterion)
        sa.Column("delivered_outcomes_score", sa.Float(), nullable=True),
        sa.Column("trajectory_score", sa.Float(), nullable=True),
        sa.Column("ownership_under_adversity_score", sa.Float(), nullable=True),
        sa.Column("learning_velocity_score", sa.Float(), nullable=True),
        sa.Column("consistency_score", sa.Float(), nullable=True),
        # Overall weighted score
        sa.Column("overall_score", sa.Float(), nullable=False),
        # Risk flags (observable, non-demographic cohorts)
        sa.Column("risk_flags", postgresql.JSON(), nullable=True),
        # Recording timestamp
        sa.Column("recorded_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        # Foreign keys
        sa.ForeignKeyConstraint(["candidate_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="CASCADE"),
    )

    # Indices for common queries
    op.create_index(
        "ix_winner_family_assessments_candidate_id",
        "winner_family_assessments",
        ["candidate_id"],
    )
    op.create_index(
        "ix_winner_family_assessments_position_id",
        "winner_family_assessments",
        ["position_id"],
    )
    op.create_index(
        "ix_winner_family_assessments_company_id",
        "winner_family_assessments",
        ["company_id"],
    )
    op.create_index(
        "ix_winner_family_assessments_recorded_at",
        "winner_family_assessments",
        ["recorded_at"],
    )


def downgrade():
    """Drop winner_family_assessments table."""
    op.drop_table("winner_family_assessments")
