# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase, get_table_name
from typing import Dict


class ReviewModel:
    """Database operations for reviews"""

    """Handles review insertion into the database"""

    def insert_review(self, review: Dict):
        """Insert a new review into the database"""
        supabase = get_supabase()
        response = supabase.table(get_table_name("reviews")).insert(review).execute()
        if not response.data:
            raise ValueError("Failed to insert review to database")
        return response.data[0]
    
    def get_reviews_by_college(self, college_slug: str):
        """Get all reviews for a specific college"""
        #Todo: update to support offset pagination
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select("*")
            .eq("college_slug", college_slug)
            .execute()
        )
        if not response.data:
            raise ValueError("No reviews found for this college")
        return response.data

    def get_ratings_rows(self, college_slug: str):
        """Get raw rating rows for a specific college"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select(
                "campus_safety,"
                "peer_inclusivity,"
                "institution_inclusivity,"
                "student_language,"
                "staff_language,"
                "disability_community_access,"
                "accommodations_reliability,"
                "campus_accessibility"
            )
            .eq("college_slug", college_slug)
            .execute()
        )
        if not response.data:
            raise ValueError("No ratings found for this college")
        return response.data
    
