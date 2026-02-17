from app.db import get_supabase, get_table_name
from typing import Dict


class EmailModel:
    """Given an email, check if it exists in the database"""

    def email_exists(self, email: str) -> bool:
        supabase = get_supabase()
        response = (
            supabase.from_(get_table_name("emailing list"))
            .select("email", count="exact")
            .eq("email", email)
            .execute()
        )
        return (response.count or 0) > 0

    """Given an email, add it to the database"""

    def insert_email(self, email: str) -> Dict[str, str]:
        supabase = get_supabase()
        response = (
            supabase.from_(get_table_name("emailing list"))
            .insert({"email": email})
            .execute()
        )
        if not response.data:
            raise ValueError("Failed to insert email")

        return {"message": "Email inserted successfully"}
