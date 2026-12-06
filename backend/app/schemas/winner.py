"""Winner signal extraction schemas (E-3)."""
from enum import Enum
from pydantic import BaseModel, Field


class VerificationTier(str, Enum):
    asserted = "asserted"
    corroborated = "corroborated"
    verified = "verified"


class Claim(BaseModel):
    text: str
    source_line: int | None = None
    category: str = Field(
        ...,
        description="outcome | trajectory | ownership | learning | consistency"
    )
    quantified: bool = False
    target_entity: str | None = None
    verification_tier: VerificationTier = VerificationTier.asserted
    confidence: float = Field(0.5, ge=0.0, le=1.0)
    supporting_evidence: list[str] = Field(default_factory=list)


class WinnerSignals(BaseModel):
    claims: list[Claim] = Field(default_factory=list)
    signal_family_scores: dict[str, float] = Field(
        default_factory=lambda: {
            "delivered_outcomes": 0.0,
            "trajectory": 0.0,
            "ownership_under_adversity": 0.0,
            "learning_velocity": 0.0,
            "consistency": 0.0,
        }
    )
    overall_score: float = Field(0.0, ge=0.0, le=1.0)
    risk_flags: list[str] = Field(default_factory=list)
    weights_used: dict[str, float] = Field(default_factory=dict)
