from app.db import get_supabase, get_table_name
from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest
from app.models import college_model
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
        {
            "safety_overall": 4.5,
            "inclusivity_overall": 4.5,
            "a11y_overall": 3.5,
            "num_reviews": 10,
        },
    )
    assert update_avgs.get("safety_overall") == 4.5
    assert update_avgs.get("inclusivity_overall") == 4.5
    assert update_avgs.get("a11y_overall") == 3.5
    assert update_avgs.get("num_reviews") == 10


def test_filter_colleges_by_state():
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


def test_filter_colleges_dcc_only():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    slugs = ["test-dcc-true", "test-dcc-false"]
    supabase.table(table).delete().in_("slug", slugs).execute()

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


def test_filter_colleges_safety_threshold():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    slugs = ["safe-college", "unsafe-college"]
    supabase.table(table).delete().in_("slug", slugs).execute()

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


def test_filter_colleges_sort_a11y_high_low_with_nulls():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    # Use a unique state "ZZ" so we can be sure we're only testing against the colleges we
    # just inserted and not the rest of the DB
    slugs = ["test-high", "test-low", "test-null"]
    test_state = "ZZ"

    supabase.table(table).delete().in_("slug", slugs).execute()

    supabase.table(table).insert(
        [
            {
                "slug": "test-low",
                "name": "Low Score",
                "state": test_state,
                "city": "Test City",
                "a11y_overall": 1.0,
            },
            {
                "slug": "test-high",
                "name": "High Score",
                "state": test_state,
                "city": "Test City",
                "a11y_overall": 5.0,
            },
            {
                "slug": "test-null",
                "name": "Unrated",
                "state": test_state,
                "city": "Test City",
                "a11y_overall": None,
            },
        ]
    ).execute()

    try:
        # Filter by the test_state to ignore the rest of the DB
        criteria = FilterCollegesRequest(state=test_state, sort_by="a11y_high_low")
        results = model.filter_colleges(criteria)

        # results should contain only the 3 colleges
        assert len(results) == 3

        # Verify our sort pushed NULL to the bottom:
        assert results[0]["slug"] == "test-high"  # 5.0 first
        assert results[1]["slug"] == "test-low"  # 1.0 second
        assert results[2]["slug"] == "test-null"  # NULL last

    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_multiple_filters_and_sort_combined_works():
    """
    Combine state filter, safety threshold,
    and accessibility sorting to ensure multiple criteria work together.
    """
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    test_state = "TS"  # test state abbreviation is TS
    slugs = ["it-high-safe", "it-low-safe", "it-high-unsafe", "it-other-state"]

    # Cleanup
    supabase.table(table).delete().in_("slug", slugs).execute()

    supabase.table(table).insert(
        [
            {
                "slug": "it-high-safe",
                "name": "WA High A11y Safe",
                "state": test_state,
                "city": "S1",
                "a11y_overall": 5.0,
                "safety_overall": 4.5,
            },
            {
                "slug": "it-low-safe",
                "name": "WA Low A11y Safe",
                "state": test_state,
                "city": "S2",
                "a11y_overall": 2.0,
                "safety_overall": 4.0,
            },
            {
                "slug": "it-high-unsafe",
                "name": "WA High A11y Unsafe",
                "state": test_state,
                "city": "S3",
                "a11y_overall": 5.0,
                "safety_overall": 1.0,
            },
            {
                "slug": "it-other-state",
                "name": "Other State",
                "state": "OR",
                "city": "Portland",
                "a11y_overall": 5.0,
                "safety_overall": 5.0,
            },
        ]
    ).execute()

    try:
        # try filters where state is TS (test state), the minimum safety is 3.0 and
        # we sort by a11y high to low.
        criteria = FilterCollegesRequest(
            state=test_state, min_safety=3.0, sort_by="a11y_high_low"
        )

        results = model.filter_colleges(criteria)

        # Check Filtering:
        # Should exclude 'it-other-state' (wrong state)
        # and 'it-high-unsafe' (safety too low)
        assert len(results) == 2

        slug_results = [c["slug"] for c in results]
        assert "it-high-safe" in slug_results
        assert "it-low-safe" in slug_results

        # Check Sorting:
        # 'it-high-safe' (5.0) must come before 'it-low-safe' (2.0)
        assert results[0]["slug"] == "it-high-safe"
        assert results[1]["slug"] == "it-low-safe"

    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_search_colleges_multi_field():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()

    # Unique slugs and a specific search term "Apple"
    slugs = ["search-name", "search-city", "search-state", "search-none"]

    # Cleanup before starting
    supabase.table(table).delete().in_("slug", slugs).execute()

    supabase.table(table).insert(
        [
            {
                "slug": "search-name",
                "name": "Apple University",
                "city": "Cupertino",
                "state": "CA",
            },
            {
                "slug": "search-city",
                "name": "Tech Institute",
                "city": "Apple Valley",
                "state": "MN",
            },
            {
                "slug": "search-state",
                "name": "Fruit State College",
                "city": "Orlando",
                "state": "AP",  # 'AP' contains 'Ap'
            },
            {
                "slug": "search-none",
                "name": "Banana College",
                "city": "Miami",
                "state": "FL",
            },
        ]
    ).execute()

    try:
        # Search for "Ap" (Case-insensitive)
        results = model.search_colleges("ap")

        # We only care about our test slugs to avoid noise
        found_slugs = [c["slug"] for c in results if c["slug"] in slugs]

        assert len(found_slugs) == 3
        assert "search-name" in found_slugs  # Matches Name
        assert "search-city" in found_slugs  # Matches City
        assert "search-state" in found_slugs  # Matches State
        assert "search-none" not in found_slugs  # Matches nothing

    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_filter_colleges_pagination_range_uses_start_and_limit(monkeypatch):
    """
    Unit test for pagination math only.

    We fake the Supabase query builder so we can assert the exact `.range(start, stop)`
    values without depending on real DB rows.
    """

    class FakeQuery:
        def __init__(self):
            self.range_args = None

        def select(self, *_args, **_kwargs):
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def gte(self, *_args, **_kwargs):
            return self

        def order(self, *_args, **_kwargs):
            return self

        def range(self, start, stop):
            # Capture the exact pagination bounds passed by CollegeModel.
            self.range_args = (start, stop)
            return self

        def execute(self):
            # Return a response-like object that matches what the model expects.
            return type("Response", (), {"data": []})()

    class FakeSupabase:
        def __init__(self):
            # Keep one query object so we can inspect calls after model execution.
            self.query = FakeQuery()

        def table(self, _name):
            # Mimic `supabase.table(...)` by returning our fake query chain.
            return self.query

    fake_supabase = FakeSupabase()
    # Replace get_supabase() in the model module with our fake client.
    monkeypatch.setattr(college_model, "get_supabase", lambda: fake_supabase)

    criteria = FilterCollegesRequest(page=3, limit=5)
    CollegeModel().filter_colleges(criteria)

    # page=3, limit=5 -> start=(3*5)-5=10, stop=10+5-1=14
    assert fake_supabase.query.range_args == (10, 14)


def test_get_num_colleges_applies_filters_and_returns_count(monkeypatch):
    """Unit test count query filter wiring without hitting real DB."""

    class FakeQuery:
        def __init__(self):
            self.eq_calls = []
            self.gte_calls = []
            self.or_calls = []

        def select(self, *_args, **_kwargs):
            return self

        def eq(self, key, value):
            self.eq_calls.append((key, value))
            return self

        def gte(self, key, value):
            self.gte_calls.append((key, value))
            return self

        def or_(self, expr):
            self.or_calls.append(expr)
            return self

        def execute(self):
            return type("Response", (), {"count": 2})()

    class FakeSupabase:
        def __init__(self):
            self.query = FakeQuery()

        def table(self, _name):
            return self.query

    fake_supabase = FakeSupabase()
    monkeypatch.setattr(college_model, "get_supabase", lambda: fake_supabase)

    criteria = FilterCollegesRequest(
        state="CA",
        has_disability_cultural_center=True,
        min_safety=3.5,
        min_inclusivity=2.5,
    )

    count = CollegeModel().get_num_colleges(criteria)

    assert count == 2
    assert ("state", "CA") in fake_supabase.query.eq_calls
    assert (
        "dcc.eq.true,accessibility_info->>has_disability_cultural_center.eq.true"
        in fake_supabase.query.or_calls
    )
    assert ("safety_overall", 3.5) in fake_supabase.query.gte_calls
    assert ("inclusivity_overall", 2.5) in fake_supabase.query.gte_calls


def test_get_num_colleges_returns_zero_when_count_is_none(monkeypatch):
    """Unit test defensive fallback when backend returns null count."""

    class FakeQuery:
        def select(self, *_args, **_kwargs):
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def gte(self, *_args, **_kwargs):
            return self

        def execute(self):
            return type("Response", (), {"count": None})()

    class FakeSupabase:
        def __init__(self):
            self.query = FakeQuery()

        def table(self, _name):
            return self.query

    fake_supabase = FakeSupabase()
    monkeypatch.setattr(college_model, "get_supabase", lambda: fake_supabase)

    count = CollegeModel().get_num_colleges(FilterCollegesRequest())

    assert count == 0


@pytest.mark.parametrize("sort_by", ["a11y_high_low", "alphabetical", "looking_for"])
def test_pages_have_every_college_once(sort_by):
    def page(number, limit):
        criteria = FilterCollegesRequest(
            sort_by=sort_by,
            page=number,
            limit=limit,
            looking_for="has_disability_cultural_center,has_asl_program",
        )
        return [c["slug"] for c in CollegeModel().filter_colleges(criteria)]

    everything = page(1, 100)
    pages = [
        slug
        for number in range(1, len(everything) // 4 + 2)
        for slug in page(number, 4)
    ]
    assert pages == everything
    assert len(set(pages)) == len(pages)


def test_search_puts_the_biggest_college_first():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()
    sizes = {"size-none": None, "size-small": 900, "size-big": 50000}
    slugs = list(sizes)
    supabase.table(table).delete().in_("slug", slugs).execute()
    supabase.table(table).insert(
        [
            {
                "slug": slug,
                "name": f"Zzquorn College {slug}",
                "city": "Test City",
                "state": "TS",
                "university_summary": {"total_enrollment": size} if size else None,
            }
            for slug, size in sizes.items()
        ]
    ).execute()

    try:
        expected = ["size-big", "size-small", "size-none"]
        found = model.search_colleges("zzquorn test")
        assert [college["slug"] for college in found] == expected
        listed = model.filter_colleges(FilterCollegesRequest(q="test zzquorn"))
        assert [college["slug"] for college in listed] == expected
        assert model.get_num_colleges(FilterCollegesRequest(q="zzquorn big")) == 1
    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_search_by_website_or_name_and_state():
    supabase = get_supabase()
    table = get_table_name("colleges")
    model = CollegeModel()
    rows = [
        ("site-ohio", "Zzquorn University-Oxford", "OH", "zzquorn.edu/"),
        ("site-branch", "Zzquorn Branch", "NY", "https://www.zzquorn.edu/branch"),
        ("site-other", "Zzquorn Other", "FL", "www.notzzquorn.edu"),
    ]
    slugs = [row[0] for row in rows]
    supabase.table(table).delete().in_("slug", slugs).execute()
    supabase.table(table).insert(
        [
            {"slug": s, "name": n, "city": "Test City", "state": st, "inst_url": url}
            for s, n, st, url in rows
        ]
    ).execute()

    try:
        for text, expected in {
            "https://zzquorn.edu/": {"site-ohio", "site-branch"},
            "zzquorn ohio": {"site-ohio"},
            "zzquorn oh": {"site-ohio"},
            "zzquorn new york": {"site-branch"},
        }.items():
            found = model.search_colleges(text)
            assert {college["slug"] for college in found} == expected, text
            criteria = FilterCollegesRequest(q=text)
            assert model.get_num_colleges(criteria) == len(expected), text
    finally:
        supabase.table(table).delete().in_("slug", slugs).execute()


def test_what_someone_looks_for_comes_first_and_hides_nothing():
    supabase = get_supabase()
    table = get_table_name("colleges")
    rows = {
        "look-none": {"accessibility_info": None},
        "look-no": {"accessibility_info": {"has_asl_program": False}},
        "look-asl": {"accessibility_info": {"has_asl_program": True}},
        "look-center": {"accessibility_info": {}, "dcc": True},
        "look-both": {"accessibility_info": {"has_asl_program": True}, "dcc": True},
    }
    supabase.table(table).delete().in_("slug", list(rows)).execute()
    for slug, row in rows.items():
        college = {"slug": slug, "name": f"Zzlook {slug}", "city": "X", "state": "WA"}
        supabase.table(table).insert({**college, **row}).execute()

    def page(number, limit):
        criteria = FilterCollegesRequest(
            q="zzlook",
            sort_by="looking_for",
            looking_for="has_disability_cultural_center,has_asl_program,bad.eq.1",
            page=number,
            limit=limit,
        )
        return [c["slug"] for c in CollegeModel().filter_colleges(criteria)]

    try:
        expected = ["look-both", "look-asl", "look-center", "look-no", "look-none"]
        assert page(1, 10) == expected
        assert page(1, 2) + page(2, 2) + page(3, 2) == expected
        assert page(4, 2) == []
    finally:
        supabase.table(table).delete().in_("slug", list(rows)).execute()
