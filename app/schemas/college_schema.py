from pydantic import BaseModel, Field
from typing import Optional


class Ratings(BaseModel):
    a11y_overall: Optional[float] = None
    safety_overall: Optional[float] = None
    inclusivity_overall: Optional[float] = None


class CollegeShortResponse(BaseModel):
    slug: str
    name: str
    city: str
    state: str
    ratings: Ratings
    num_reviews: int = 0

    class Config:
        from_attributes = True


class FilterCollegesRequest(BaseModel):
    # Words to look for in the name, city or state, or a web address
    q: Optional[str] = None
    # e.g. "a11y_high_low", "looking_for", "flattest_campus", "alphabetical", etc.
    sort_by: str = "a11y_high_low"
    # With "looking_for": programs and services to put first, such as
    # "has_asl_program,has_braille_courses". Colleges without them come after
    looking_for: str = ""
    state: Optional[str] = None
    has_detailed_info: Optional[bool] = None
    school_type: Optional[str] = None
    school_ownership: Optional[str] = None
    campus_size: Optional[str] = None
    has_disability_cultural_center: Optional[bool] = None
    has_deaf_culture_center: Optional[bool] = None
    has_asl_program: Optional[bool] = None
    has_disability_studies_program: Optional[bool] = None
    has_deaf_studies_program: Optional[bool] = None
    has_braille_courses: Optional[bool] = None
    has_autism_program: Optional[bool] = None
    has_deaf_hoh_program: Optional[bool] = None
    has_intellectual_disability_program: Optional[bool] = None
    has_ld_adhd_program: Optional[bool] = None
    has_disability_coaching: Optional[bool] = None
    has_disability_tutoring: Optional[bool] = None
    has_disability_testing: Optional[bool] = None
    # Comma-separated allowlisted keys for CeDaR accommodations, services, counseling,
    # and IPEDS campus/online services
    accommodations: Optional[str] = None
    services: Optional[str] = None
    counseling: Optional[str] = None
    campus_services: Optional[str] = None
    terrain: Optional[str] = None
    min_transit: float = 0.0
    min_walkability: float = 0.0
    good_air_quality: Optional[bool] = None
    has_sidewalk_map: Optional[bool] = None
    min_a11y: float = 0.0
    min_safety: float = 0.0
    min_inclusivity: float = 0.0
    limit: int = 12
    page: int = 1


class CollegeSearchRequest(BaseModel):
    # The search query string (e.g., "Washington")
    q: str = ""
