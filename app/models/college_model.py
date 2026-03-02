from app.db import get_supabase, get_table_name
from typing import Dict

from app.schemas.college_schema import FilterCollegesRequest


class CollegeModel:
    """Database operations for colleges"""

    def get_college_by_slug(self, slug: str):
        """Get a college by its slug"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("*")
            .eq("slug", slug)
            .execute()
        )
        if not response.data:
            raise ValueError("College not found")
        return response.data[0]

    def update_college(self, slug: str, data: Dict):
        """Update a college's information"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .update(data)
            .eq("slug", slug)
            .execute()
        )
        if not response.data:
            raise ValueError("Failed to update college")
        return response.data[0]

    def filter_colleges(self, criteria: FilterCollegesRequest):
        """
        Filter colleges based on the given criteria.
        criteria can include:
        -Sorting by a11y_overall (high to low) or alphabetically by name
        -Filtering by state (e.g., only show colleges in CA)
        -Filtering for colleges that have a disability cultural center
        -Filtering for colleges with minimum safety and inclusivity scores
        """

        supabase = get_supabase()
        table_query = supabase.table(get_table_name("colleges")).select("*")

        query = table_query

        if criteria.state:
            query = query.eq("state", criteria.state)

        if criteria.has_disability_cultural_center is True:
            query = query.eq("dcc", True)

        if criteria.min_safety > 0:
            query = query.gte("safety_overall", criteria.min_safety)

        if criteria.min_inclusivity > 0:
            query = query.gte("inclusivity_overall", criteria.min_inclusivity)

        if criteria.sort_by == "a11y_high_low":
            query = query.order("a11y_overall", desc=True)
        elif criteria.sort_by == "alphabetical":
            query = query.order("name", desc=False)

        response = query.limit(criteria.limit).execute()
        results = response.data

        # secondadry sorting for a11y_high_low to ensure unrated colleges come last in sorting
        # default sort by desc puts None/Null values first because it assumes null is larger than everything,
        # so we add some cleanup here to make sure unrated colleges come last in a11y_high_low sorting.
        if criteria.sort_by == "a11y_high_low":
            results.sort(
                key=lambda x: (
                    # First tie-breaker: Is it unrated? (True/1 goes after False/0)
                    x.get("a11y_overall") in [None],
                    # Second tie-breaker: The actual score (Negated for High-to-Low)
                    -(
                        float(x.get("a11y_overall"))
                        if x.get("a11y_overall") not in [None, "-"]
                        else 0
                    ),
                )
            )

        return results
