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
        raw_data = CollegeModel().filter_colleges(criteria)
        filtered_colleges = []
        for college in raw_data:
            # format the college as frontend expects
            college = CollegeService._format_college(college)
            filtered_colleges.append(college)

        return filtered_colleges

    @staticmethod
    def get_college_by_slug(slug: str):
        college = CollegeModel().get_college_by_slug(slug)
        if college:
            return CollegeService._format_college(college)
        return None

    @staticmethod
    def get_num_colleges(criteria: FilterCollegesRequest):
        return CollegeModel().get_num_colleges(criteria)

    @staticmethod
    def _format_college(college):
        """Format a single college's data to match frontend expectations
        {id: 1,
        slug: "test-university-city-state",
        name: "Test University",
        city: "City",
        state: "ST",
        ratings: {
            a11y_overall: 4.5,
            safety_overall: 4.2,
            inclusivity_overall: 4.8
        },
        num_reviews: 42}
        """
        college["ratings"] = {
            "a11y_overall": college.get("a11y_overall"),
            "safety_overall": college.get("safety_overall"),
            "inclusivity_overall": college.get("inclusivity_overall"),
        }
        return college

    @staticmethod
    def search_colleges(query: str, limit: int = 10):
        """
        fuzzy search for colleges.
        Returns the top `limit` colleges that best match the query.
        """
        if not query or not query.strip():
            return []

        colleges = CollegeModel().search_colleges(query, limit)
        return [CollegeService._format_college(c) for c in colleges]
