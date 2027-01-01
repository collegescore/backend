"""Save data to the per-source tables and merge it into colleges.

See migrations/002_college_sources.sql and 010_id_programs.sql, which create the tables
and the merge.
"""

from __future__ import annotations

from typing import Any, Dict, List, Set

from app.db import get_table_name, using_test_tables

BATCH_SIZE = 500


def save_source(supabase: Any, source: str, rows: List[Dict[str, Any]]) -> None:
    """Add or replace rows in one source's table, e.g. "cedar"."""
    for start in range(0, len(rows), BATCH_SIZE):
        table = supabase.table(get_table_name(f"college_{source}"))
        table.upsert(rows[start : start + BATCH_SIZE]).execute()


def remove_others(supabase: Any, source: str, keep: Set[str]) -> List[str]:
    """Remove colleges that are no longer in a source. Returns their slugs."""
    name = get_table_name(f"college_{source}")
    saved = supabase.table(name).select("college_slug").execute().data
    gone = sorted({row["college_slug"] for row in saved} - keep)
    if gone:
        supabase.table(name).delete().in_("college_slug", gone).execute()
    return gone


def merge_sources(supabase: Any) -> int:
    """Rebuild the merged columns. Returns how many colleges changed."""
    result = supabase.rpc(
        "merge_college_sources", {"use_test_tables": using_test_tables()}
    ).execute()
    return int(result.data)
