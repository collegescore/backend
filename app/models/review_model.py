# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase, get_table_name
from typing import Dict

from app.schemas.review_schema import ReviewRequest
from app.lib.utils import get_pagination_range


class ReviewModel:
    """Database operations for reviews"""

    def insert_review(self, review: Dict):
        """Insert a new review into the database"""
        supabase = get_supabase()
        response = supabase.table(get_table_name("reviews")).insert(review).execute()
        if not response.data:
            raise ValueError("Failed to insert review to database")
        return response.data[0]

    def get_reviews_by_college(self, criteria: ReviewRequest):
        """Get a page n with k reviews for a specific college
        criteria can include:
        -College slug to filter reviews
        -Page number for pagination
        -Limit for how many reviews to return for a page
        """

        # range for pagination
        start_index, stop_index = get_pagination_range(
            criteria.page,
            criteria.limit,
        )

        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select("*")
            .eq("college_slug", criteria.college_slug)
            .range(start_index, stop_index)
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
                "campus_accessibility,"
                "accessibility_rating,"
                "safety_rating,"
                "inclusivity_rating,"
                "category_ratings"
            )
            .eq("college_slug", college_slug)
            .execute()
        )
        if not response.data:
            raise ValueError("No ratings found for this college")
        return response.data

    def get_num_reviews(self, college_slug: str):
        """Get the number of reviews for a specific college"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select("id", count="exact", head=True)
            .eq("college_slug", college_slug)
            .execute()
        )
        return response.count
