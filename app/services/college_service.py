from app.models.college_model import CollegeModel


class CollegeService:
    """Business logic for college-related data"""

    @staticmethod
    def get_initial_search_colleges():
        """
        Returns the default top-rated colleges for the search page.
        Currently, these are the 12 colleges with the highest a11y_overall scores.
        """
        return CollegeModel().get_top_12_by_a11y()
