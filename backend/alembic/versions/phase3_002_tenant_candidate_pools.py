"""Phase 3 Workstream 2: Tenant-scoped candidate pools.

Creates candidate_pool_members table to associate candidates with tenant companies.
Enables scoped ranking and rescue operations per tenant.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "phase3_002_tenant_pools"
down_revision = "phase3_001_outcome_calibration"
branch_labels = None
depends_on = None


def upgrade():
    """Create candidate_pool_members table with tenant scoping."""

    op.create_table(
        "candidate_pool_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("added_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("source", sa.String(255), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["candidate_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["added_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("company_id", "candidate_user_id", name="uq_pool_member_company_candidate"),
    )

    op.create_index("ix_candidate_pool_members_company_id", "candidate_pool_members", ["company_id"])
    op.create_index("ix_candidate_pool_members_candidate_user_id", "candidate_pool_members", ["candidate_user_id"])


def downgrade():
    """Drop candidate_pool_members table."""
    op.drop_index("ix_candidate_pool_members_candidate_user_id", table_name="candidate_pool_members")
    op.drop_index("ix_candidate_pool_members_company_id", table_name="candidate_pool_members")
    op.drop_table("candidate_pool_members")
