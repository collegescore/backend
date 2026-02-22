from app.db import get_supabase, get_table_name
from typing import Dict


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
    
    def get_top_9_by_a11y(self):
        """
        Fetches 9 colleges with the top a11y_overall scores.
        If there are any ties, the tied colleges are sorted alphabetically by name.
        """
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("*")
            .not_.is_("a11y_overall", "null")
            .order("a11y_overall", desc=True)
            .order("name", desc=False)
            .limit(9)
            .execute()
        )
        return response.data
