from fastapi import APIRouter, Depends
from app.services.college_service import CollegeService
from app.schemas.college_schema import CollegeSearchRequest, CollegeShortResponse
from typing import List, Optional

router = APIRouter(prefix="/colleges", tags=["Colleges"])


@router.get("/top", response_model=List[CollegeShortResponse])
async def get_top_a11y_colleges():
    return CollegeService.get_initial_search_colleges()


@router.get("/search")
async def search_colleges(params: CollegeSearchRequest = Depends()):
    # FastAPI's Depends() with a Pydantic model allows /search?state=CA...
    return CollegeService.search_colleges(params)
