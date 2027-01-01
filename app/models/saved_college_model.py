from typing import List

from app.db import get_supabase, get_table_name


class SavedCollegeModel:
    """The colleges each person has saved"""

    def _table(self):
        return get_supabase().table(get_table_name("saved_colleges"))

    def get_slugs(self, user_id: str) -> List[str]:
        """Newest first"""
        query = self._table().select("college_slug").eq("user_id", user_id)
        rows = query.order("created_at", desc=True).execute().data
        return [row["college_slug"] for row in rows]

    def add(self, user_id: str, slug: str) -> None:
        self._table().upsert(
            {"user_id": user_id, "college_slug": slug},
            on_conflict="user_id,college_slug",
            ignore_duplicates=True,
        ).execute()

    def remove(self, user_id: str, slug: str) -> None:
        query = self._table().delete().eq("user_id", user_id)
        query.eq("college_slug", slug).execute()
