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
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
