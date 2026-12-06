"""Outreach template models with versioning and approval state machine."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import TimestampMixin, uuid_pk


class OutreachTemplateStatus(str, enum.Enum):
    """Status of an outreach template version."""
    draft = "draft"
    pending_approval = "pending_approval"
    approved = "approved"
    deprecated = "deprecated"


class OutreachTemplate(Base, TimestampMixin):
    """Outreach template for candidate messaging (email, SMS, WhatsApp)."""
    __tablename__ = "outreach_templates"

    id: Mapped[uuid.UUID] = uuid_pk()

    # Tenant/company scoping
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Template identity
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(nullable=True)
    type: Mapped[str] = mapped_column(String(50), nullable=False)  # 'email', 'sms', 'whatsapp'

    # Active version reference for quick lookup
    active_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("outreach_template_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Creator tracking
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Soft delete
    is_archived: Mapped[bool] = mapped_column(nullable=False, default=False)
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_outreach_templates_tenant_id", tenant_id),
        Index("ix_outreach_templates_type", type),
    )

    def __repr__(self) -> str:
        return f"OutreachTemplate({self.name}, v{self.version_count}, {self.type})"


class OutreachTemplateVersion(Base, TimestampMixin):
    """A versioned snapshot of an outreach template with approval state."""
    __tablename__ = "outreach_template_versions"

    id: Mapped[uuid.UUID] = uuid_pk()

    # Relationships
    template_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("outreach_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Versioning
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)

    # Content (Jinja2 templates with {{variable}} placeholders)
    subject_template: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    body_template: Mapped[str] = mapped_column(nullable=False)

    # Approval state machine
    status: Mapped[OutreachTemplateStatus] = mapped_column(
        SAEnum(OutreachTemplateStatus, name="outreach_template_status"),
        nullable=False,
        default=OutreachTemplateStatus.draft,
    )

    # Approval chain
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    submitted_for_approval_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    approved_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    rejection_reason: Mapped[Optional[str]] = mapped_column(nullable=True)
    rejected_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    rejected_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Channel-specific configuration
    channel_config: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    # Custom metadata
    extra_metadata: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        Index("ix_outreach_template_versions_template_id", template_id),
        Index("ix_outreach_template_versions_status", status),
        Index("ix_outreach_template_versions_version_number", template_id, version_number),
    )

    def __repr__(self) -> str:
        return f"OutreachTemplateVersion({self.template_id}, v{self.version_number}, {self.status})"
