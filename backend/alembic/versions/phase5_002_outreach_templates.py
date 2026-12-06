"""Phase 5 Job 2: Outreach Templates & Versioning.

Creates outreach_templates and outreach_template_versions tables
for per-tenant template management with approval workflow.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "phase5_002_outreach_templates"
down_revision = "phase5_001_pending_actions"
branch_labels = None
depends_on = None


def upgrade():
    """Create outreach template tables."""

    # Create status enum for template versions
    status_enum = postgresql.ENUM(
        "draft", "pending_approval", "approved", "deprecated",
        name="outreach_template_status"
    )
    status_enum.create(op.get_bind(), checkfirst=True)

    # Create outreach_templates table
    op.create_table(
        "outreach_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.func.gen_random_uuid()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_outreach_templates_tenant_id", "outreach_templates", ["tenant_id"])
    op.create_index("ix_outreach_templates_type", "outreach_templates", ["type"])

    # Create outreach_template_versions table (FK to self for active_version_id)
    op.create_table(
        "outreach_template_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.func.gen_random_uuid()),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("subject_template", sa.String(255), nullable=True),
        sa.Column("body_template", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("submitted_for_approval_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("rejected_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("channel_config", postgresql.JSONB(), nullable=True),
        sa.Column("extra_metadata", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["template_id"], ["outreach_templates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["submitted_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rejected_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_outreach_template_versions_template_id", "outreach_template_versions", ["template_id"])
    op.create_index("ix_outreach_template_versions_status", "outreach_template_versions", ["status"])
    op.create_index("ix_outreach_template_versions_version_number", "outreach_template_versions", ["template_id", "version_number"])

    # Add FK from outreach_templates to outreach_template_versions (after both tables exist)
    op.create_foreign_key(
        "fk_outreach_templates_active_version_id",
        "outreach_templates",
        "outreach_template_versions",
        ["active_version_id"],
        ["id"],
        ondelete="SET NULL"
    )


def downgrade():
    """Drop outreach template tables."""
    op.drop_constraint(
        "fk_outreach_templates_active_version_id",
        "outreach_templates",
        type_="foreignkey"
    )

    op.drop_index("ix_outreach_template_versions_version_number", table_name="outreach_template_versions")
    op.drop_index("ix_outreach_template_versions_status", table_name="outreach_template_versions")
    op.drop_index("ix_outreach_template_versions_template_id", table_name="outreach_template_versions")
    op.drop_table("outreach_template_versions")

    op.drop_index("ix_outreach_templates_type", table_name="outreach_templates")
    op.drop_index("ix_outreach_templates_tenant_id", table_name="outreach_templates")
    op.drop_table("outreach_templates")

    # Drop enum type
    op.execute("DROP TYPE IF EXISTS outreach_template_status")
