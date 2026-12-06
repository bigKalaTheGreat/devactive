from typing import Optional

from pydantic import BaseModel


class MessageCreate(BaseModel):
    content: str
    experience_id: Optional[int] = None