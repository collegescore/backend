from app.db import get_supabase, get_table_name
from app.models.college_model import CollegeModel
import pytest


def test_get_college_by_slug_success():
    supabase = get_supabase()
    colleges_table = get_table_name("colleges")

    college_slug = "test-college-avg"

    # Ensure clean slate for this slug
    supabase.table(colleges_table).delete().eq("slug", college_slug).execute()

    # Insert a test college
    supabase.table(colleges_table).insert(
        {
            "slug": college_slug,
            "name": "Test College",
            "city": "college city",
            "state": "CS",
        }
    ).execute()

    college = CollegeModel().get_college_by_slug(college_slug)
    assert college is not None
    assert college.get("slug") == college_slug
    assert college.get("name") == "Test College"
    assert college.get("city") == "college city"
    assert college.get("state") == "CS"

    # Cleanup
    supabase.table(colleges_table).delete().eq("slug", college_slug).execute()


def test_get_college_by_slug_not_found():
    supabase = get_supabase()
    colleges_table = get_table_name("colleges")

    college_slug = "non-existent-college"

    # Ensure clean slate for this slug
    supabase.table(colleges_table).delete().eq("slug", college_slug).execute()

    with pytest.raises(ValueError, match="College not found"):
        CollegeModel().get_college_by_slug(college_slug)

    # Cleanup
    supabase.table(colleges_table).delete().eq("slug", college_slug).execute()


def test_update_college_avgs():
    supabase = get_supabase()
    colleges_table = get_table_name("colleges")

    college_slug = "test-college-avg"

    # Ensure clean slate for this slug
    supabase.table(colleges_table).delete().eq("slug", college_slug).execute()

    # Add test colleges existing data
    supabase.table(colleges_table).insert(
        {
            "slug": college_slug,
            "name": "Test College",
            "city": "college city",
            "state": "CS",
            "safety_overall": 4,
            "inclusivity_overall": 4,
            "a11y_overall": 3,
        }
    ).execute()

    update_avgs = CollegeModel().update_college(
        college_slug,
        {"safety_overall": 4.5, "inclusivity_overall": 4.5, "a11y_overall": 3.5},
    )
    assert update_avgs.get("safety_overall") == 4.5
    assert update_avgs.get("inclusivity_overall") == 4.5
    assert update_avgs.get("a11y_overall") == 3.5
