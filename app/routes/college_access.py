"""Lets college staff ask to update their college, and update it once approved."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.college_access_schema import (
    CollegeAccess,
    CollegeAccessRequest,
    CollegeDetails,
)
from app.services.college_access_service import CollegeAccessService
from app.utils.auth import get_current_claims, get_current_user_id

router = APIRouter(prefix="/colleges/{slug}")


@router.get("/access", response_model=CollegeAccess)
def get_access(slug: str, user_id: str = Depends(get_current_user_id)):
    return {"status": CollegeAccessService.get_status(user_id, slug)}


@router.post("/access", response_model=CollegeAccess)
def request_access(
    slug: str,
    request: CollegeAccessRequest,
    claims: Dict[str, Any] = Depends(get_current_claims),
):
    # The address comes from the person's account, so that it is proven to be theirs
    email = claims.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Your account needs an email")
    try:
        result = CollegeAccessService.request_access(
            claims["sub"], email, slug, request
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"status": result}


@router.post("/updates", status_code=status.HTTP_204_NO_CONTENT)
def update_college(
    slug: str, details: CollegeDetails, user_id: str = Depends(get_current_user_id)
) -> None:
    try:
        CollegeAccessService.update_college(user_id, slug, details)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
