"""Resume schemas."""
from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ResumeResponse(BaseModel):
    """Resume response."""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_type: Optional[str] = None
    raw_narrative: Optional[str] = None
    parsed_data: Optional[dict] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ResumeListResponse(BaseModel):
    """List of resumes."""
    resumes: list[ResumeResponse]
    total: int
