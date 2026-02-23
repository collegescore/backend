from pydantic import BaseModel
from typing import Optional


class CollegeShortResponse(BaseModel):
    slug: str
    name: str
    city: str
    state: str
    a11y_overall: Optional[float] = 0.0
    safety_overall: Optional[float] = 0.0
    inclusivity_overall: Optional[float] = 0.0
    num_reviews: int = 0

    class Config:
        from_attributes = True
