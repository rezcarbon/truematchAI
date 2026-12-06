"""Pending action model — durable store for A2 actions awaiting approval."""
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
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import TimestampMixin, uuid_pk


class PendingActionStatus(str, enum.Enum):
    """State of a pending action."""
    pending = "pending"  # Awaiting first approval
    approved = "approved"  # Approved once; can be re-edited and re-approved
    rejected = "rejected"  # User declined; terminal state
    executed = "executed"  # Has run once and completed
    expired = "expired"  # Older version replaced by edited version


class PendingAction(Base, TimestampMixin):
    """Durable store for A2 actions awaiting approval or execution.

    Single-use approvals: once executed, approval_by_id is cleared for idempotency.
    Editable before approval: payload_version increments on edit before re-approval.
    """
    __tablename__ = "pending_actions"

    id: Mapped[uuid.UUID] = uuid_pk()

    # Tenant/company scoping (required)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Action metadata
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)
    tier: Mapped[str] = mapped_column(String(3), nullable=False)

    # Payload & versioning
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    payload_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # State machine
    status: Mapped[PendingActionStatus] = mapped_column(
        SAEnum(PendingActionStatus, name="pending_action_status"),
        nullable=False,
        default=PendingActionStatus.pending,
    )

    # Approval chain
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    approval_requested_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    edited_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    edited_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    executed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    executed_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    execution_result: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    rejection_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    rejection_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejected_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # TTL policy
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_pending_actions_tenant_id", tenant_id),
        Index("ix_pending_actions_status", status),
        Index("ix_pending_actions_created_by_id", created_by_id),
        Index("ix_pending_actions_action_type", action_type),
        Index("ix_pending_actions_expires_at", expires_at, postgresql_where=status == "pending"),
    )

    def __repr__(self) -> str:
        return f"PendingAction({self.action_type} v{self.payload_version}, status={self.status})"
