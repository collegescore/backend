import os
from supabase import create_client

_supabase_instance = None


def get_table_name(base_name: str) -> str:
    use_test_tables = os.getenv("USE_TEST_TABLES", "false").lower() == "true"
    prefix = os.getenv("TEST_TABLE_PREFIX", "test_")
    return f"{prefix}{base_name}" if use_test_tables else base_name


def get_supabase():
    # Return either the real or mock Supabase client based on environment.
    global _supabase_instance
    if _supabase_instance:
        return _supabase_instance

    # TODO: Add mock Supabase client for testing

    # create real Supabase client
    else:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SECRET_KEY")
        if not url or not key:
            raise RuntimeError("Missing Supabase credentials in environment.")
        _supabase_instance = create_client(url, key)

    return _supabase_instance
