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

    def get_top_12_by_a11y(self):
        """
        Fetches 12 colleges with the top a11y_overall scores.
        If there are any ties, the tied colleges are sorted alphabetically by name.
        """
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("*")
            .not_.is_("a11y_overall", "null")
            .order("a11y_overall", desc=True)
            .order("name", desc=False)
            .limit(12)
            .execute()
        )
        return response.data

    def filter_colleges(self, criteria: FilterCollegesRequest):
        """
        Returns colleges that match the given filter criteria. 
        The criteria can include:
        -Sorting by a11y_overall (high to low) or alphabetically by name
        -Filtering by state (e.g., only show colleges in CA)
        -Filtering for colleges that have a disability cultural center
        -Filtering for colleges with minimum safety and inclusivity scores
        """
        supabase = get_supabase()
        query = supabase.table(get_table_name("colleges")).select("*")

        # Always filter out nulls for a clean search result
        query = query.not_.is_("a11y_overall", "null")

        if criteria.state:
            query = query.eq("state", criteria.state)

        # if this box is unchecked, we want to return colleges with and
        # without disability cultural centers. So only if the box is checked true do we need to filter.
        if criteria.has_disability_cultural_center is True:
            query = query.eq("dcc", True)

        if criteria.min_safety > 0:
            query = query.gte("safety_overall", criteria.min_safety)

        if criteria.min_inclusivity > 0:
            query = query.gte("inclusivity_overall", criteria.min_inclusivity)

        # Sorting logic mapping
        if criteria.sort_by == "a11y_high_low":
            query = query.order("a11y_overall", desc=True)
        elif criteria.sort_by == "alphabetical":
            query = query.order("name", desc=False)

        response = query.limit(criteria.limit).execute()
        return response.data
