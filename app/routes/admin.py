"""Pages for the people who run College Score. Every route needs an administrator."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.admin_schema import ApprovalDecision, ReviewToApprove
from app.services.moderation_service import ModerationService
from app.utils.auth import get_current_admin_id

router = APIRouter(prefix="/admin", dependencies=[Depends(get_current_admin_id)])


@router.get("/reviews", response_model=list[ReviewToApprove])
def list_reviews(decided: bool = False):
    """Reviews with written answers: those waiting, or those already decided."""
    return ModerationService.list_reviews(decided)


@router.post("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
def decide_review(
    review_id: UUID,
    decision: ApprovalDecision,
    admin_id: str = Depends(get_current_admin_id),
) -> None:
    try:
        ModerationService.decide(str(review_id), list(decision.show), admin_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
