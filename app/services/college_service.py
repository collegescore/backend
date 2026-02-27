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
        formatted_colleges = []
        for college in raw_data:
            # Move the flat keys into the nested 'ratings' dictionary to match what
            # the frontend expects
            college["ratings"] = {
                "a11y_overall": college.get("a11y_overall"),
                "safety_overall": college.get("safety_overall"),
                "inclusivity_overall": college.get("inclusivity_overall"),
            }
            formatted_colleges.append(college)
            
        return formatted_colleges
