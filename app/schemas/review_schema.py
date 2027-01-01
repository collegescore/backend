# How review data flows in and out of the API
# validates incoming request data
# defines what responses look like
# ensure type safety and consistency
from uuid import UUID
from pydantic import BaseModel
from typing import Dict, Literal, Union, Optional, List
from app.schemas.college_schema import Ratings

ReviewVisibility = Literal["public", "aggregates_only", "withdrawn"]
IdentityVisibility = Literal["public", "aggregates_only", "private"]

AnswerValue = Union[
    str,
    int,
    float,
    bool,
    List[str],
    Dict[str, Union[int, float]],
    None,
]


class ReviewAnswers(BaseModel):
    answers: Dict[str, AnswerValue]


class ReviewResponse(BaseModel):
    message: str
    id: Optional[str] = None


class ReviewURLParams(BaseModel):
    page: int = 1
    limit: int = 4
    sort: Optional[str] = None  # example of sorting parameter for future features


class ReviewRequest(ReviewURLParams):  # extend url params to include slug (path param)
    college_slug: str


class ReviewerContext(BaseModel):
    age_category: Optional[str] = None
    race_ethnicity: Optional[str] = None
    race_ethnicity_text: Optional[str] = None
    first_generation_student: Optional[str] = None
    use_a11y_services: Optional[str] = None
    is_disabled: Optional[str] = None
    disability_categories: Optional[List[str]] = None
    disability_identity: Optional[str] = None
    is_lgbtq: Optional[str] = None
    lgbtq_identity: Optional[str] = None


class ReviewStructure(BaseModel):
    id: UUID
    college_slug: str
    review_date: str
    # Legacy written fields (backward compatibility)
    share_accommodations_text: Optional[str] = None
    share_challenges_text: Optional[str] = None
    share_positive_text: Optional[str] = None
    share_groups_text: Optional[str] = None
    # Revised 4-step review fields
    relationship_to_university: Optional[str] = None
    attendance_start_year: Optional[int] = None
    attendance_end_year: Optional[int] = None
    attendance_recency: Optional[str] = None
    experience_text: Optional[str] = None
    topics: Optional[List[str]] = None
    category_ratings: Optional[Dict[str, float]] = None
    reviewer_context: Optional[ReviewerContext] = None
    ratings: Ratings
    identities: Optional[List[str]] = None


class MyReviewItem(BaseModel):
    id: UUID
    college_slug: str
    college_name: Optional[str] = None
    review_date: str
    visibility: ReviewVisibility
    share_identities: bool
    disability_visibility: IdentityVisibility = "private"
    other_identities_visibility: IdentityVisibility = "private"
    disability_categories: Optional[List[str]] = None
    rejected: bool = False
    reviewed_by_mod: bool = False
    show_experience: bool = False
    relationship_to_university: Optional[str] = None
    experience_text: Optional[str] = None
    topics: Optional[List[str]] = None
    ratings: Ratings


class UpdateMyReviewRequest(BaseModel):
    visibility: Optional[ReviewVisibility] = None
    share_identities: Optional[bool] = None
    disability_visibility: Optional[IdentityVisibility] = None
    other_identities_visibility: Optional[IdentityVisibility] = None
