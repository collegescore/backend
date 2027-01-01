# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase, get_table_name
from typing import Dict, List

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
            .eq("rejected", False)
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
            .eq("rejected", False)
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
            .eq("rejected", False)
            .execute()
        )
        return response.count

    def get_reviews_with_text(self, text_columns: List[str], decided: bool):
        """Reviews with any written answer: the oldest waiting, or the latest decided"""
        query = (
            get_supabase()
            .table(get_table_name("reviews"))
            .select("*")
            .or_(",".join(f"{column}.not.is.null" for column in text_columns))
        )
        if decided:
            query = query.is_("reviewed_by_mod", True).order("moderated_at", desc=True)
        else:
            query = query.not_.is_("reviewed_by_mod", True).order("created_at")
        return query.limit(100).execute().data

    def update_review(self, review_id: str, changes: Dict):
        response = (
            get_supabase()
            .table(get_table_name("reviews"))
            .update(changes)
            .eq("id", review_id)
            .execute()
        )
        if not response.data:
            raise ValueError("Review not found")
        return response.data[0]
