# Represents how data is stored in the database
# Talks to Supabase to perform CRUD operations on the review data
from app.db import get_supabase
from typing import Dict

class ReviewModel:
    """Database operations for reviews"""
    
    '''Handles review insertion into the database'''
    def insert_review(self, review: Dict):
        """Insert a new review into the database"""
        supabase = get_supabase()
        response = supabase.table("reviews").insert(review).execute()
        if not response.data:
            raise ValueError("Failed to insert review to database")
        return response.data
        