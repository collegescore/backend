from typing import Any, Dict, List, Literal, Optional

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


class AccessRequest(BaseModel):
    """Someone who asked to update a college"""

    id: str
    college_slug: str
    email: str
    role: str
    note: Optional[str] = None
    status: str
    created_at: str


class AccessDecision(BaseModel):
    approve: bool


class CollegeUpdate(BaseModel):
    id: int
    college_slug: str
    created_at: str
    data: Dict[str, Any]
    # Only a college's latest update can be undone
    is_latest: bool
