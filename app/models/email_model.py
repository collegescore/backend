from app.db import get_supabase, get_table_name
from typing import Dict


class EmailModel:

    '''Given an email, check if it exists in the database'''
    def email_exists(email: str) -> bool:
        supabase = get_supabase()
        response = (
            supabase 
            .from_(get_table_name("emails"))
            .select("Count(*) as count")
            .eq("email", email)
            .execute()
        )
        return response.data[0]["count"] > 0
    
    '''Given an email, add it to the database'''
    def insert_email(email: str) -> Dict[str, str]:
        supabase = get_supabase()
        response = (
            supabase
            .from_(get_table_name("emails"))
            .insert({"email": email})
            .execute()
        )
        if not response.data:
            raise ValueError("Failed to insert email")
        
        return {"message": "Email added successfully"}