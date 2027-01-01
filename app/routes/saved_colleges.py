"""The signed-in person's own list of saved colleges. Nobody else can see it."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.models.college_model import CollegeModel
from app.models.saved_college_model import SavedCollegeModel
from app.utils.auth import get_current_user_id

MAX_SAVED = 100

router = APIRouter(prefix="/me/saved-colleges")


class SavedCollege(BaseModel):
    slug: str
    name: str
    city: Optional[str] = None
    state: Optional[str] = None


@router.get("", response_model=List[SavedCollege])
def get_saved_colleges(user_id: str = Depends(get_current_user_id)):
    slugs = SavedCollegeModel().get_slugs(user_id)
    if not slugs:
        return []
    colleges = {c["slug"]: c for c in CollegeModel().get_colleges_by_slugs(slugs)}
    return [colleges[slug] for slug in slugs if slug in colleges]


@router.put("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def save_college(slug: str, user_id: str = Depends(get_current_user_id)) -> None:
    model = SavedCollegeModel()
    saved = model.get_slugs(user_id)
    if slug in saved:
        return
    if len(saved) >= MAX_SAVED:
        raise HTTPException(
            status_code=409,
            detail=f"You can save up to {MAX_SAVED} colleges. Remove one first.",
        )
    if not CollegeModel().get_colleges_by_slugs([slug]):
        raise HTTPException(status_code=404, detail="College not found")
    model.add(user_id, slug)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def remove_college(slug: str, user_id: str = Depends(get_current_user_id)) -> None:
    SavedCollegeModel().remove(user_id, slug)
