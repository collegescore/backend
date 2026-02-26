from fastapi import APIRouter, Depends
from app.services.college_service import CollegeService
from app.schemas.college_schema import FilterCollegesRequest, CollegeShortResponse
from typing import List, Optional

router = APIRouter(prefix="/colleges", tags=["Colleges"])


@router.get("/top", response_model=List[CollegeShortResponse])
async def get_top_a11y_colleges():
    return CollegeService.get_initial_search_colleges()


@router.get("/search")
async def filter_colleges(params: FilterCollegesRequest = Depends()):
    # FastAPI's Depends() with a Pydantic model allows /search?state=CA...
    return CollegeService.filter_colleges(params)
