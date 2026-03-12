def get_pagination_range(page: int, limit: int) -> tuple[int, int]:
    """Convert 1-based page and limit into Supabase range(start, stop)."""
    start_index = (page * limit) - limit
    stop_index = start_index + limit - 1
    return start_index, stop_index
