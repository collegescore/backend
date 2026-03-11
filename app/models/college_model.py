from app.db import get_supabase, get_table_name
from typing import Dict

from app.lib.utils import get_pagination_range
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
        table = supabase.table(get_table_name("colleges"))

        # range for pagination
        start_index, stop_index = get_pagination_range(
            criteria.page,
            criteria.limit,
        )

        # Helper to apply the common filters (state, dcc, safety, etc.)
        def apply_base_filters(q):
            if criteria.state:
                q = q.eq("state", criteria.state)
            if criteria.has_disability_cultural_center is True:
                q = q.eq("dcc", True)
            if criteria.min_safety > 0:
                q = q.gte("safety_overall", criteria.min_safety)
            if criteria.min_inclusivity > 0:
                q = q.gte("inclusivity_overall", criteria.min_inclusivity)
            return q

        query = apply_base_filters(table.select("*"))

        # Sort by accessability score
        if criteria.sort_by == "a11y_high_low":
            query = query.order("a11y_overall", desc=True, nullsfirst=False)

        # Sort by name
        if criteria.sort_by == "alphabetical":
            query = query.order("name", desc=False)

        response = query.range(start_index, stop_index).execute()
        return response.data
