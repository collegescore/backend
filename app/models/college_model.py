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
        table = supabase.table(get_table_name("colleges"))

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

        # SPECIAL HANDLING: Accessibility High-to-Low
        if criteria.sort_by == "a11y_high_low":
            # 1. First, try to fill the 12 slots with ONLY colleges that have ratings
            rated_query = apply_base_filters(table.select("*"))
            rated_query = rated_query.not_.is_("a11y_overall", "null").order(
                "a11y_overall", desc=True
            )
            rated_res = rated_query.limit(criteria.limit).execute()

            final_results = rated_res.data

            # 2. If we found fewer than 12 rated colleges, fill the rest with unrated ones
            if len(final_results) < criteria.limit:
                remaining_slots = criteria.limit - len(final_results)
                unrated_query = apply_base_filters(table.select("*"))
                unrated_query = unrated_query.is_("a11y_overall", "null").order(
                    "name", desc=False
                )
                unrated_res = unrated_query.limit(remaining_slots).execute()
                final_results.extend(unrated_res.data)

            return final_results

        query = apply_base_filters(table.select("*"))
        if criteria.sort_by == "alphabetical":
            query = query.order("name", desc=False)

        response = query.limit(criteria.limit).execute()
        return response.data
