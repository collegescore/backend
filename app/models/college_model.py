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
