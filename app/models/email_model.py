from app.db import get_supabase, get_table_name
from typing import Dict, Optional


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

    def insert_email(
        self, email: str, target_college: Optional[str] = None
    ) -> Dict[str, str]:
        supabase = get_supabase()
        row: Dict[str, str] = {"email": email}
        if target_college:
            row["target_college"] = target_college
        response = supabase.from_(get_table_name("emailing list")).insert(row).execute()
        if not response.data:
            raise ValueError("Failed to insert email")

        return {"message": "Email inserted successfully"}
