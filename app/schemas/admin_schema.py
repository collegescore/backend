from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

WrittenAnswer = Literal[
    "experience", "accommodations", "challenges", "positive", "groups", "identity"
]
HiddenReason = Literal["test", "offensive", "other"]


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
    reason: Optional[HiddenReason] = None
    note: Optional[str] = None


class ApprovalDecision(BaseModel):
    show: List[WrittenAnswer]
    # Why the other answers are hidden, for administrators only
    reason: Optional[HiddenReason] = None
    note: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def other_needs_a_note(self):
        self.note = (self.note or "").strip() or None
        if self.reason == "other" and not self.note:
            raise ValueError("Say what the other reason is")
        if self.reason != "other":
            self.note = None
        return self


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
    # The person's email, unless their account or request is gone
    updated_by: Optional[str] = None
    # Set when an administrator added this row to undo that update
    undoes: Optional[int] = None
    # Only a college's latest update can be undone
    is_latest: bool
