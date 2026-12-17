from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class UsageRecord(BaseModel):
    """Privacy-minimized aggregate usage for one chat or evaluation run."""

    project_id: str = Field(..., min_length=1, max_length=120)
    conversation_id: str = Field(..., min_length=1, max_length=140)
    usage_type: Literal["chat", "evaluation"] = "chat"
    channel: Literal["web", "telegram"] = "web"
    conversation_title: Optional[str] = Field(default=None, max_length=160)
    questions: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    reported_calls: int = Field(default=0, ge=0)
    unreported_calls: int = Field(default=0, ge=0)
    model: Optional[str] = None
    created_at: datetime
    updated_at: datetime
