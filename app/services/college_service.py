from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest


class CollegeService:
    """Business logic for college-related data"""

    @staticmethod
    def get_initial_search_colleges():
        """
        Returns the default top-rated colleges for the search page.
        Currently, these are the 12 colleges with the highest a11y_overall scores.
        """
        return CollegeModel().get_top_12_by_a11y()

    @staticmethod
    def filter_colleges(criteria: FilterCollegesRequest):
        # Business logic goes here (e.g., logging searches, modifying criteria)
        return CollegeModel().filter_colleges(criteria)
