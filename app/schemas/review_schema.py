# How review data flows in and out of the API
# validates incoming request data
# defines what responses look like
# ensure type safety and consistency
from pydantic import BaseModel
from typing import Dict, Union, Optional, List

AnswerValue = Union[str, int, bool, List[str], None]


class ReviewAnswers(BaseModel):
    answers: Dict[str, AnswerValue]


class ReviewResponse(BaseModel):
    message: str
    id: Optional[str] = None
