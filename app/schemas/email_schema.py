from typing import Optional
from pydantic import BaseModel


class EmailPayload(BaseModel):
    email: str
    target_college: Optional[str] = None
