"""Winner family assessments — family-level scores for outcome calibration.

Records the scores from each winner signal family (trajectory, pedigree, substance,
velocity, consistency) for each candidate, enabling post-hoc analysis of predictiveness
and calibration of decision weights based on hiring outcomes.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Float,
    ForeignKey,
    Index,
    JSON,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import TimestampMixin


class WinnerFamilyAssessment(Base, TimestampMixin):
    """Records family-level scores from winner signal computation.

    Used for outcome calibration: join to HiringOutcome by candidate_id to compute
    per-family predictiveness (mean hired vs mean not-hired), then adjust CognitiveState
    decision weights based on predictiveness deltas.
    """

    __tablename__ = "winner_family_assessments"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid4
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    resume_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resumes.id", ondelete="CASCADE"),
        nullable=False,
    )
    position_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    company_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    ranking_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )

    # Family-level scores (each maps to a decision family)
    delivered_outcomes_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    trajectory_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ownership_under_adversity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    learning_velocity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Overall weighted score (sum of family scores weighted by decision_weights)
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)

    # Risk flags: observable, non-demographic cohorts
    # E.g. {"rescue_path": True, "claim_tier": "enterprise", ...}
    # Never inferred demographics, never used to block/reject
    risk_flags: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # When this assessment was recorded (usually during ranking execution)
    recorded_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default="NOW()"
    )


__all__ = ["WinnerFamilyAssessment"]
