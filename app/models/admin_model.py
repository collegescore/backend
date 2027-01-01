from app.db import get_supabase


class AdminModel:
    """The people who run College Score. One list, for real and test tables."""

    def is_admin(self, user_id: str) -> bool:
        response = (
            get_supabase()
            .table("admins")
            .select("user_id")
            .eq("user_id", user_id)
            .execute()
        )
        return bool(response.data)
