from typing import List, Literal, Optional

from pydantic import BaseModel

WrittenAnswer = Literal[
    "experience", "accommodations", "challenges", "positive", "groups", "identity"
]


class AnswerToApprove(BaseModel):
    answer: WrittenAnswer
    texts: List[str]
    shown: bool


class ReviewToApprove(BaseModel):
    """Has no user ID, because administrators do not need to know who wrote it."""

    id: str
    college_slug: str
    created_at: Optional[str] = None
    relationship: Optional[str] = None
    answers: List[AnswerToApprove]


class ApprovalDecision(BaseModel):
    show: List[WrittenAnswer]
