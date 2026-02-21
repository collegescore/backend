from pydantic import BaseModel

class CollegeBase(BaseModel):
    slug: str
    name: str
    city: str
    state: str
    a11y_overall: float
    safety_overall: float
    inclusivity_overall: float
    num_reviews: int

    class Config:
        from_attributes = True # Allows Pydantic to read SQLAlchemy models