from typing import Annotated, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Line = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Paragraphs = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)
]
Url = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=500, pattern=r"^https?://[^\s/]+\.\S+$"
    ),
]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=200,
        pattern=r"^[^\s@?&]+@[^\s@?&]+\.[^\s@?&]+$",
    ),
]


class CollegeAccess(BaseModel):
    """Whether the signed-in person can update a college"""

    status: Literal["none", "pending", "approved", "declined"]


class CollegeAccessRequest(BaseModel):
    role: Line
    note: Optional[Annotated[str, StringConstraints(max_length=1000)]] = None


class CollegeDetails(BaseModel):
    """Everything a college can edit. Empty means that the site shows nothing."""

    model_config = ConfigDict(extra="forbid")

    dso_phone: Optional[Line] = None
    dso_email: Optional[Email] = None
    dso_url: Optional[Url] = None
    has_disability_cultural_center: Optional[bool] = None
    has_deaf_culture_center: Optional[bool] = None
    has_disability_studies_program: Optional[bool] = None
    has_asl_program: Optional[bool] = None
    accommodations_provided: Optional[List[Line]] = Field(default=None, max_length=60)
    campus_accessibility_notes: Optional[Paragraphs] = None
    counseling_services: Optional[Paragraphs] = None
    health_services: Optional[Paragraphs] = None

    @field_validator("*", mode="before")
    @classmethod
    def empty_is_none(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        # Keep False, which means "no"
        return None if value == [] else value
