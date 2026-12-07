"""Front door session persistence — DB-backed conversational state.

Enables front-door conversations to survive process restart by storing serialized
orchestrator state (stage, brief, capability_profile, elicited_fields, pending_gap).
Sessions are scoped to user: a session_id presented by a different user loads as new.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, JSON, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import TimestampMixin


class FrontDoorSession(Base, TimestampMixin):
    """Persistent storage for front-door session state.

    Stores the full conversational state from FrontDoorOrchestrator:
    - stage: Current stage (intake, interrogation, ranking, complete)
    - brief: Serialized RoleBrief (JSON)
    - capability_profile: Serialized CapabilityProfile (JSON)
    - elicited_fields: Set of fields that have been asked + answered (JSON list)
    - pending_gap: Gap currently being asked before answer arrives (string)

    Sessions are scoped to user: session_id presented by different user loads as new.
    DB row is source of truth; in-memory _orchestrators dict is write-through cache only.
    """

    __tablename__ = "front_door_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True,
    )
    stage: Mapped[str] = mapped_column(String(50), nullable=False, default="intake")
    brief: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    capability_profile: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    elicited_fields: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=[]
    )
    pending_gap: Mapped[str | None] = mapped_column(String(255), nullable=True)
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_front_door_sessions_user_id", "user_id"),
        Index("ix_front_door_sessions_created_at", "created_at"),
    )


__all__ = ["FrontDoorSession"]
