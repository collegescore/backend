# How review data flows in and out of the API
# validates incoming request data
# defines what responses look like
# ensure type safety and consistency
from uuid import UUID
from pydantic import BaseModel
from typing import Dict, Union, Optional, List
from app.schemas.college_schema import Ratings

AnswerValue = Union[str, int, bool, List[str], None]


class ReviewAnswers(BaseModel):
    answers: Dict[str, AnswerValue]


class ReviewResponse(BaseModel):
    message: str
    id: Optional[str] = None


class ReviewRequest(BaseModel):
    college_slug: str
    start_index: int = 0
    limit: int = 6


class ReviewStructure(BaseModel):
    id: UUID
    college_slug: str
    review_date: str
    share_accommodations_text: Optional[str] = None
    share_challenges_text: Optional[str] = None
    share_positive_text: Optional[str] = None
    share_groups_text: Optional[str] = None
    ratings: Ratings
    identities: Optional[List[str]] = None
