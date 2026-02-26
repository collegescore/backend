from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest


class CollegeService:
    """Business logic for college-related data"""

    @staticmethod
    def filter_colleges(criteria: FilterCollegesRequest):
        """
        Returns colleges that match the given filter criteria.
        The criteria can include:
        -Sorting by a11y_overall (high to low) or alphabetically by name
        -Filtering by state (e.g., only show colleges in CA)
        -Filtering for colleges that have a disability cultural center
        -Filtering for colleges with minimum safety and inclusivity scores
        """
        return CollegeModel().filter_colleges(criteria)
