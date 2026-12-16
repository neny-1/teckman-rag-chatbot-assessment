from pydantic import BaseModel, Field
from typing import Optional

# define the request schema for the process route
class ProcessRequest(BaseModel):
    file_id: Optional[str] = None
    chunk_size: int = Field(default=1000, ge=100, le=5000)
    overlap_size: int = Field(default=150, ge=0, le=1000)
    do_reset: bool = False
