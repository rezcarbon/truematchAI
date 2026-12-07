"""Company request and response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class CompanyCreateRequest(BaseModel):
    """Request to create a new company."""

    name: str = Field(..., min_length=1, max_length=255, description="Company name")
    domain: Optional[str] = Field(
        None, max_length=255, description="Company domain"
    )
    plan: str = Field(
        default="free", max_length=64, description="Billing plan (free, pro, enterprise)"
    )
    governance_config: Optional[dict] = Field(
        None, description="Per-company governance overrides"
    )


class CompanyResponse(BaseModel):
    """Company response with all fields."""

    id: UUID
    name: str
    domain: Optional[str] = None
    plan: str
    governance_config: Optional[dict] = None
    outreach_enabled: bool = True
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OutreachSwitchUpdate(BaseModel):
    """Request to set the tenant outreach kill switch."""

    outreach_enabled: bool = Field(
        ...,
        description="False engages the kill switch: all outreach execution is blocked for the company",
    )


class SeedCandidate(BaseModel):
    """Candidate data for seeding."""

    name: str = Field(..., min_length=1, max_length=255, description="Candidate name")
    email: str = Field(..., description="Candidate email")
    resume_text: str = Field(..., description="Full resume/CV text")
    parsed_data: Optional[dict] = Field(
        None, description="Pre-parsed candidate data (work_experience, skills, education, achievements)"
    )


class SeedCandidatesRequest(BaseModel):
    """Request to seed candidates for a company."""

    candidates: list[SeedCandidate] = Field(
        ..., min_items=1, max_items=20, description="List of candidates to seed (1-20)"
    )


class SeedCandidateResponse(BaseModel):
    """Response for a seeded candidate."""

    candidate_id: UUID
    resume_id: UUID
    name: str
    email: str


class SeedCandidatesResponse(BaseModel):
    """Response from seed candidates endpoint."""

    created: list[SeedCandidateResponse] = Field(description="Successfully created candidates")
    skipped: list[dict] = Field(default_factory=list, description="Skipped candidates (already exist)")
