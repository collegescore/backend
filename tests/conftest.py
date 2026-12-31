import sys
import os
import pytest
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Load environment variables for tests
load_dotenv(BACKEND_DIR / ".env")


# If no test tables are enabled, skip these tests
def _skip_if_no_test_tables():
    if os.getenv("USE_TEST_TABLES", "true").strip().lower() == "false":
        pytest.skip("USE_TEST_TABLES is not enabled")
    if not os.getenv("SUPABASE_URL") or not os.getenv("SUPABASE_SECRET_KEY"):
        pytest.skip("Supabase credentials are not set")


# Ensure tests that require test tables are skipped if not enabled
@pytest.fixture
def db_required():
    """Fixture to be used only by tests that need a real Supabase connection"""
    _skip_if_no_test_tables()
