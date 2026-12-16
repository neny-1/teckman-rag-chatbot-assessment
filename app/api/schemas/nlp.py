from pydantic import BaseModel, Field
from typing import List, Literal, Optional


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)

class PushRequest(BaseModel):
    do_reset:Optional[int]=0

class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    limit: int = Field(default=5, ge=1, le=20)
    conversation_history: List[ChatMessage] = Field(default_factory=list, max_length=12)
