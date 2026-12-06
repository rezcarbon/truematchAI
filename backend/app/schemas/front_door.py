"""Front door schemas: role brief intake, capability profile, intake progress."""
from __future__ import annotations

from typing import Optional, List
from pydantic import BaseModel, Field


class RoleBrief(BaseModel):
    """Role brief from conversational intake (Stage 1)."""
    
    title: str = Field(min_length=1, max_length=255, description="Job title or role name")
    seniority: Optional[str] = Field(
        default=None,
        description="Seniority level (junior, mid, senior, lead, etc.)"
    )
    domain: Optional[str] = Field(
        default=None,
        description="Industry or domain (backend, frontend, data, cloud, etc.)"
    )
    team_size: Optional[str] = Field(
        default=None,
        description="Expected team size or structure (e.g., '5-10', 'solo', 'team lead')"
    )
    budget_signal: Optional[str] = Field(
        default=None,
        description="Budget flexibility (flexible, constrained, negotiable, etc.)"
    )
    urgency: Optional[str] = Field(
        default=None,
        description="Hiring urgency (high, medium, low, flexible)"
    )


class CapabilityProfile(BaseModel):
    """Extracted and validated capability profile (Stage 2 output)."""

    title: str = Field(min_length=1, max_length=255, description="Canonical job title")
    seniority: Optional[str] = Field(default=None, description="Seniority classification")
    domain: Optional[str] = Field(default=None, description="Domain or industry")
    required_capabilities: List[str] = Field(
        default_factory=list,
        description="Must-have capabilities"
    )
    nice_to_have_capabilities: List[str] = Field(
        default_factory=list,
        description="Nice-to-have capabilities (E-5 addition)"
    )
    preferred_capabilities: List[str] = Field(
        default_factory=list,
        description="Nice-to-have capabilities (backward compat alias)"
    )
    experience_years: Optional[int] = Field(
        default=None,
        ge=0,
        le=100,
        description="Minimum years of experience required"
    )
    team_size: Optional[str] = Field(default=None, description="Team structure")
    work_location: Optional[str] = Field(
        default=None,
        description="Work location (on-site, remote, hybrid)"
    )
    hard_constraints: List[str] = Field(
        default_factory=list,
        description="Non-negotiable constraints or certifications"
    )
    disqualifiers: List[str] = Field(
        default_factory=list,
        description="Explicit disqualifying conditions (E-5 addition: candidate rules-out criteria)"
    )


class IntakeProgress(BaseModel):
    """Progress tracking through intake stages."""
    
    stage: str = Field(
        description="Current stage (intake, interrogation, ranking, complete)"
    )
    percent_complete: int = Field(
        ge=0,
        le=100,
        description="Percentage of stage complete"
    )
    missing_fields: List[str] = Field(
        default_factory=list,
        description="Fields still needed from recruiter"
    )
    next_question: Optional[str] = Field(
        default=None,
        description="The next clarifying question to ask"
    )
