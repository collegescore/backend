# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase, get_table_name
from typing import Dict

class ReviewModel:
    """Database operations for reviews"""
    
    '''Handles review insertion into the database'''
    def insert_review(self, review: Dict):
        """Insert a new review into the database"""
        supabase = get_supabase()
        response = supabase.table(get_table_name("reviews")).insert(review).execute()
        if not response.data:
            raise ValueError("Failed to insert review to database")
        return response.data[0]
    
    def get_avg_ratings(self, college_slug: str):
        """Get all ratings for a specific college"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("reviews"))
            .select(
                "avg(campus_safety) as safety_score,"
                "avg(peer_inclusivity+institution_inclusivity+student_language+staff_language) as inclusivity_score,"
                "avg(disability_community_access+accommodations_reliability+campus_accessibility) as accessibility_score"
            )
            .eq("college_slug", college_slug)
            .execute()
        )
        if not response.data:
            raise ValueError("No ratings found for this college")
        return response.data[0]
