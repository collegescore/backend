# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase, get_table_name
from typing import Dict, List, Optional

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

    def get_reviews_by_college(
        self, criteria: ReviewRequest, published_before: Optional[str] = None
    ):
        """Get a page n with k public, non-rejected reviews for a specific college.
        When published_before is provided, only reviews created on or before that
        timestamp are returned so newly submitted reviews wait for the next batch refresh.
        """

        # range for pagination
        start_index, stop_index = get_pagination_range(
            criteria.page,
            criteria.limit,
        )

        supabase = get_supabase()
        query = (
            supabase.table(get_table_name("reviews"))
            .select("*")
            .eq("college_slug", criteria.college_slug)
            .eq("rejected", False)
            .eq("visibility", "public")
        )
        if published_before:
            query = query.lte("created_at", published_before)
        response = query.range(start_index, stop_index).execute()
        if not response.data:
            raise ValueError("No reviews found for this college")
        return response.data

    def get_ratings_rows(
        self, college_slug: str, created_before: Optional[str] = None
    ):
        """Get raw rating and opt-in identity rows for a specific college (public + aggregates_only, excluding rejected/withdrawn)"""
        supabase = get_supabase()
        query = (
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
                "category_ratings,"
                "share_identities,"
                "disability_visibility,"
                "other_identities_visibility,"
                "disability_categories,"
                "is_disabled,"
                "use_a11y_services,"
                "is_lgbtq,"
                "first_generation_student,"
                "age_category,"
                "race_ethnicity"
            )
            .eq("college_slug", college_slug)
            .eq("rejected", False)
            .neq("visibility", "withdrawn")
        )
        if created_before:
            query = query.lte("created_at", created_before)
        response = query.execute()
        if not response.data:
            raise ValueError("No ratings found for this college")
        return response.data

    def get_num_reviews(self, college_slug: str):
        """Get the number of active (non-rejected, non-withdrawn) reviews for a specific college"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select("id", count="exact", head=True)
            .eq("college_slug", college_slug)
            .eq("rejected", False)
            .neq("visibility", "withdrawn")
            .execute()
        )
        return response.count or 0

    def get_role_counts(
        self, college_slug: str, published_before: Optional[str] = None
    ) -> Dict[str, int]:
        """Count canonicalized relationship_to_university values across published public reviews for a college."""
        from app.privacy import canonicalize_relationship

        supabase = get_supabase()
        query = (
            supabase.table(get_table_name("reviews"))
            .select("relationship_to_university")
            .eq("college_slug", college_slug)
            .eq("rejected", False)
            .eq("visibility", "public")
        )
        if published_before:
            query = query.lte("created_at", published_before)
        response = query.execute()
        counts: Dict[str, int] = {}
        for row in response.data or []:
            canonical = canonicalize_relationship(row.get("relationship_to_university"))
            if canonical:
                counts[canonical] = counts.get(canonical, 0) + 1
        return counts

    def get_reviews_by_user(self, user_id: str) -> List[Dict]:
        """Get all reviews submitted by the given user, newest first."""
        response = (
            get_supabase()
            .table(get_table_name("reviews"))
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return response.data or []

    def get_review_by_id_for_user(self, review_id: str, user_id: str) -> Dict:
        """Fetch a single review owned by the given user."""
        response = (
            get_supabase()
            .table(get_table_name("reviews"))
            .select("*")
            .eq("id", review_id)
            .eq("user_id", user_id)
            .execute()
        )
        if not response.data:
            raise ValueError("Review not found")
        return response.data[0]

    def update_review_for_user(
        self, review_id: str, user_id: str, changes: Dict
    ) -> Dict:
        """Update a review only if it belongs to the given user."""
        response = (
            get_supabase()
            .table(get_table_name("reviews"))
            .update(changes)
            .eq("id", review_id)
            .eq("user_id", user_id)
            .execute()
        )
        if not response.data:
            raise ValueError("Review not found")
        return response.data[0]

    def delete_review_for_user(self, review_id: str, user_id: str) -> Dict:
        """Permanently delete a review owned by the given user."""
        response = (
            get_supabase()
            .table(get_table_name("reviews"))
            .delete()
            .eq("id", review_id)
            .eq("user_id", user_id)
            .execute()
        )
        if not response.data:
            raise ValueError("Review not found")
        return response.data[0]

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
