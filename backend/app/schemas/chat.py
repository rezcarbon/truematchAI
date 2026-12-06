"""Chat schemas."""
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MessageBase(BaseModel):
    content: str = Field(..., min_length=1, max_length=10000)
    role: Optional[str] = "user"
    metadata: Optional[str] = None


class MessageCreate(MessageBase):
    conversation_id: UUID


class MessageResponse(MessageBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime


class ConversationBase(BaseModel):
    title: Optional[str] = None


class ConversationCreate(ConversationBase):
    pass


class ConversationResponse(ConversationBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    status: str
    message_count: int
    created_at: datetime
    updated_at: datetime
    archived_at: Optional[datetime] = None


class ConversationDetailResponse(ConversationResponse):
    messages: List[MessageResponse] = []


class MessageListResponse(BaseModel):
    messages: List[MessageResponse]
    total: int
    page: int
    page_size: int
