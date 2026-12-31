import os
from supabase import create_client

_supabase_instance = None


def using_test_tables() -> bool:
    # Default to test tables so a missing setting never touches real data.
    # Production must set USE_TEST_TABLES=false.
    return os.getenv("USE_TEST_TABLES", "true").strip().lower() != "false"


def get_table_name(base_name: str) -> str:
    prefix = os.getenv("TEST_TABLE_PREFIX", "test_")
    return f"{prefix}{base_name}" if using_test_tables() else base_name


def get_supabase():
    # Return either the real or mock Supabase client based on environment.
    global _supabase_instance
    if _supabase_instance:
        return _supabase_instance

    # create real Supabase client
    else:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SECRET_KEY")
        if not url or not key:
            raise RuntimeError("Missing Supabase credentials in environment.")
        _supabase_instance = create_client(url, key)

    return _supabase_instance
