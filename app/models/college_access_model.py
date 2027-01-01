from typing import Any, Dict, List, Optional

from app.db import get_supabase, get_table_name, using_test_tables


class CollegeAccessModel:
    """College staff who can update their college, and the updates they make"""

    def _editors(self):
        return get_supabase().table(get_table_name("college_editors"))

    def _updates(self):
        return get_supabase().table(get_table_name("college_updates"))

    def get_status(self, user_id: str, slug: str) -> Optional[str]:
        query = self._editors().select("status").eq("user_id", user_id)
        rows = query.eq("college_slug", slug).execute().data
        return rows[0]["status"] if rows else None

    def add_request(self, request: Dict[str, Any]) -> None:
        # Asking twice keeps the first request, and any decision about it
        self._editors().upsert(
            request, on_conflict="user_id,college_slug", ignore_duplicates=True
        ).execute()

    def get_requests(self, decided: bool) -> List[Dict[str, Any]]:
        query = self._editors().select("*")
        if decided:
            query = query.neq("status", "pending").order("decided_at", desc=True)
        else:
            query = query.eq("status", "pending").order("created_at")
        return query.limit(100).execute().data

    def decide(self, request_id: str, decision: Dict[str, Any]) -> None:
        query = self._editors().update(decision).eq("id", request_id)
        if not query.execute().data:
            raise ValueError("Request not found")

    def get_updates(
        self, slug: Optional[str] = None, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Updates to one college, or to all of them, newest first"""
        query = self._updates().select(
            "id,college_slug,data,created_at,provided_at,updated_by,undoes"
        )
        if slug:
            query = query.eq("college_slug", slug)
        return query.order("id", desc=True).limit(limit).execute().data

    def get_update_slug(self, update_id: int) -> Optional[str]:
        query = self._updates().select("college_slug").eq("id", update_id)
        rows = query.execute().data
        return rows[0]["college_slug"] if rows else None

    def get_emails(self, user_ids: List[str]) -> Dict[str, str]:
        """{user ID: email} for the people who asked to update a college"""
        query = self._editors().select("user_id,email").in_("user_id", user_ids)
        return {row["user_id"]: row["email"] for row in query.execute().data}

    def add_update(
        self, slug: str, data: Dict[str, Any], user_id: str, **extra: Any
    ) -> None:
        """Add a new row, and show it on the site. Earlier rows are kept."""
        row = {"college_slug": slug, "data": data, "updated_by": user_id, **extra}
        self._updates().insert(row).execute()
        get_supabase().rpc(
            "merge_college_sources",
            {"use_test_tables": using_test_tables(), "target_slug": slug},
        ).execute()
