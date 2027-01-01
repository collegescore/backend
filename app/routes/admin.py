"""Pages for the people who run College Score. Every route needs an administrator."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.admin_schema import (
    AccessDecision,
    AccessRequest,
    ApprovalDecision,
    CollegeUpdate,
    ReviewToApprove,
)
from app.services.college_access_service import CollegeAccessService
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
        ModerationService.decide(str(review_id), decision, admin_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/college-access", response_model=list[AccessRequest])
def list_access_requests(decided: bool = False):
    return CollegeAccessService.list_requests(decided)


@router.post("/college-access/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def decide_access(
    request_id: UUID,
    decision: AccessDecision,
    admin_id: str = Depends(get_current_admin_id),
) -> None:
    """Approve or decline a request. Declining an approved one takes access away."""
    try:
        CollegeAccessService.decide(str(request_id), decision.approve, admin_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/college-updates", response_model=list[CollegeUpdate])
def list_college_updates():
    """The latest updates, newest first"""
    return CollegeAccessService.list_updates()


@router.post(
    "/college-updates/{update_id}/undo", status_code=status.HTTP_204_NO_CONTENT
)
def undo_college_update(
    update_id: int, admin_id: str = Depends(get_current_admin_id)
) -> None:
    try:
        CollegeAccessService.undo(update_id, admin_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
