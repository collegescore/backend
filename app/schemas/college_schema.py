from dataclasses import Field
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

class CollegeSearchRequest(BaseModel):
    sort_by: str = "a11y_high_low"
    state: Optional[str] = None
    has_cultural_center: Optional[bool] = None
    min_safety: float = Field(0, ge=0, le=5)
    min_inclusivity: float = Field(0, ge=0, le=5)
    limit: int = 12