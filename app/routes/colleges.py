from fastapi import APIRouter, Depends
from app.services.college_service import CollegeService
from app.schemas.college_schema import FilterCollegesRequest, CollegeShortResponse
from typing import List, Optional

router = APIRouter(prefix="/colleges", tags=["Colleges"])


@router.get("/filter")
async def filter_colleges(params: FilterCollegesRequest = Depends()):
    # FastAPI's Depends() with a Pydantic model allows /search?state=CA...
    return CollegeService.filter_colleges(params)


@router.get("/search")
async def search_colleges(q: str = ""):
    return CollegeService.search_colleges(q)


@router.get("/filter/count")
async def get_num_colleges(params: FilterCollegesRequest = Depends()):
    return CollegeService.get_num_colleges(params)


@router.get("/compare")
async def compare_colleges(slugs: str = ""):
    """Fetch multiple colleges by comma-separated slugs for side-by-side comparison."""
    slug_list = [s.strip() for s in slugs.split(",") if s.strip()]
    return CollegeService.compare_colleges(slug_list)


"""Get college details by slug"""


@router.get("/{slug}/meta")
async def get_college_meta_by_slug(slug: str):
    return CollegeService.get_college_meta_by_slug(slug)


@router.get("/{slug}")
async def get_college_by_slug(slug: str):
    return CollegeService.get_college_by_slug(slug)
