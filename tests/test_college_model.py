from app.db import get_supabase, get_table_name
from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest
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


def test_filter_colleges_by_state(db_required):
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    slugs = ["test-ca", "test-ny"]
    supabase.table(table).delete().in_("slug", slugs).execute()

    # add fake colleges with different states to table to test filtering
    supabase.table(table).insert(
        [
            {
                "slug": "test-ca",
                "name": "CA College",
                "state": "CA",
                "city": "Los Angeles",
                "a11y_overall": 4,
            },
            {
                "slug": "test-ny",
                "name": "NY College",
                "state": "NY",
                "city": "New York",
                "a11y_overall": 4,
            },
        ]
    ).execute()

    try:
        criteria = FilterCollegesRequest(state="CA")
        results = model.filter_colleges(criteria)

        # Only check the ones we just inserted to avoid noise from existing DB data
        filtered_test_slugs = [c for c in results if c["slug"] in slugs]
        assert len(filtered_test_slugs) == 1
        assert filtered_test_slugs[0]["state"] == "CA"
    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_filter_colleges_dcc_only(db_required):
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    slugs = ["test-dcc-true", "test-dcc-false"]
    supabase.table(table).delete().in_("slug", slugs).execute()

    # ADDED 'city' to the payload here
    supabase.table(table).insert(
        [
            {
                "slug": "test-dcc-true",
                "name": "Has DCC",
                "state": "TX",
                "city": "Austin",
                "dcc": True,
                "a11y_overall": 3,
            },
            {
                "slug": "test-dcc-false",
                "name": "No DCC",
                "state": "TX",
                "city": "Houston",
                "dcc": False,
                "a11y_overall": 3,
            },
        ]
    ).execute()

    try:
        criteria = FilterCollegesRequest(has_disability_cultural_center=True)
        results = model.filter_colleges(criteria)

        slug_results = [c["slug"] for c in results]
        assert "test-dcc-true" in slug_results
        assert "test-dcc-false" not in slug_results
    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_filter_colleges_safety_threshold(db_required):
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    slugs = ["safe-college", "unsafe-college"]
    supabase.table(table).delete().in_("slug", slugs).execute()

    # ADDED 'city' to the payload here
    supabase.table(table).insert(
        [
            {
                "slug": "safe-college",
                "name": "Safe",
                "state": "WA",
                "city": "Seattle",
                "safety_overall": 4.5,
                "a11y_overall": 5,
            },
            {
                "slug": "unsafe-college",
                "name": "Unsafe",
                "state": "WA",
                "city": "Tacoma",
                "safety_overall": 1.5,
                "a11y_overall": 5,
            },
        ]
    ).execute()

    try:
        criteria = FilterCollegesRequest(min_safety=4.0)
        results = model.filter_colleges(criteria)

        slug_results = [c["slug"] for c in results]
        assert "safe-college" in slug_results
        assert "unsafe-college" not in slug_results
    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()
