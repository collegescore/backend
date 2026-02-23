from fastapi import APIRouter
from app.services.college_service import CollegeService
from app.schemas.college_schema import CollegeShortResponse
from typing import List

router = APIRouter(prefix="/colleges", tags=["Colleges"])


@router.get("/top", response_model=List[CollegeShortResponse])
async def get_top_a11y_colleges():
    return CollegeService.get_initial_search_colleges()
