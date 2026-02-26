from pydantic import BaseModel, Field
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


class FilterCollegesRequest(BaseModel):
    sort_by: str = "a11y_high_low"
    state: Optional[str] = None
    has_disability_cultural_center: Optional[bool] = None
    min_safety: float = 0.0
    min_inclusivity: float = 0.0
    limit: int = 12
