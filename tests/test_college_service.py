import pytest
from app.services.college_service import CollegeService
from app.schemas.college_schema import FilterCollegesRequest
from app.models import college_model
from app.models.college_access_model import CollegeAccessModel

# We define "raw" mock data as it would come from Supabase-- all columns at top level.
# (does not have the nested 'ratings' structure yet).
MOCK_RAW_DATA = [
    {
        "slug": "stanford",
        "name": "Stanford University",
        "city": "Stanford",
        "state": "CA",
        "a11y_overall": 4.8,
        "safety_overall": 4.2,
        "inclusivity_overall": 4.5,
        "num_reviews": 10,
    },
    {
        "slug": "bad-data-college",
        "name": "Missing Ratings College",
        "city": "Somewhere",
        "state": "NY",
        "a11y_overall": None,  # Testing how we handle Nulls
        "safety_overall": 3.0,
        "num_reviews": 12,
        # inclusivity_overall missing entirely
    },
]


def test_filter_colleges_nesting_logic(monkeypatch):
    """
    Verifies that the service correctly transforms flat DB rows
    into the nested 'ratings' structure the frontend expects.
    """

    # Mock the Model's return value
    def mock_filter(self, criteria):
        return MOCK_RAW_DATA

    monkeypatch.setattr(college_model.CollegeModel, "filter_colleges", mock_filter)

    criteria = FilterCollegesRequest(state="CA")
    results = CollegeService.filter_colleges(criteria)

    # Assertions for the first college
    stanford = results[0]
    assert "ratings" in stanford
    assert stanford["ratings"]["a11y_overall"] == 4.8
    assert stanford["ratings"]["safety_overall"] == 4.2
    assert stanford["name"] == "Stanford University"

    # Verify the flat keys were not deleted (or check if you want them gone)
    # Usually, we keep them or let the Schema filter them out later.
    assert "a11y_overall" in stanford


def test_filter_colleges_handles_missing_keys(monkeypatch):
    """
    Verifies that if the DB returns rows with missing keys,
    the service doesn't crash and provides None.
    """

    def mock_filter(self, criteria):
        return [MOCK_RAW_DATA[1]]  # The college with missing inclusivity

    monkeypatch.setattr(college_model.CollegeModel, "filter_colleges", mock_filter)

    results = CollegeService.filter_colleges(FilterCollegesRequest())

    ratings = results[0]["ratings"]
    assert ratings["a11y_overall"] is None
    assert (
        ratings["inclusivity_overall"] is None
    )  # .get() handles missing keys gracefully
    assert ratings["safety_overall"] == 3.0


def test_filter_colleges_empty_results(monkeypatch):
    """Tests service behavior when no colleges match criteria."""

    def mock_filter(self, criteria):
        return []

    monkeypatch.setattr(college_model.CollegeModel, "filter_colleges", mock_filter)

    results = CollegeService.filter_colleges(FilterCollegesRequest(state="ZZ"))
    assert results == []
    assert len(results) == 0


def test_format_college():
    """Verifies that the service correctly formats a single college's data."""
    college = {
        "slug": "stanford",
        "name": "Stanford University",
        "city": "Stanford",
        "state": "CA",
        "a11y_overall": 4.8,
        "safety_overall": 4.2,
        "inclusivity_overall": 4.5,
        "num_reviews": 10,
    }

    formatted = CollegeService._format_college(college)

    assert formatted["slug"] == "stanford"
    assert formatted["name"] == "Stanford University"
    assert formatted["ratings"]["a11y_overall"] == 4.8
    assert formatted["ratings"]["safety_overall"] == 4.2
    assert formatted["ratings"]["inclusivity_overall"] == 4.5


def test_search_colleges_formatting(monkeypatch):
    """
    Verifies that the search service returns data with the nested 'ratings' structure.
    """
    mock_data = [
        {
            "slug": "search-result",
            "name": "Search University",
            "city": "Search City",
            "state": "SS",
            "a11y_overall": 4.0,
            "safety_overall": 4.0,
            "inclusivity_overall": 4.0,
            "num_reviews": 12,
        }
    ]

    # Mock the Model search method
    def mock_search(self, query, limit=10):
        return mock_data

    monkeypatch.setattr(college_model.CollegeModel, "search_colleges", mock_search)

    # Call the service
    results = CollegeService.search_colleges("Search")

    assert len(results) == 1
    college = results[0]

    # Verify nesting logic was applied
    assert "ratings" in college
    assert college["ratings"]["a11y_overall"] == 4.0
    assert college["name"] == "Search University"
    assert college["slug"] == "search-result"


def test_search_colleges_empty_query_returns_nothing(monkeypatch):
    """
    Verifies that an empty search doesn't or returns empty.
    """
    results = CollegeService.search_colleges("")
    assert results == []


def test_get_num_colleges_delegates_to_model(monkeypatch):
    """Verifies service returns model count for given filter criteria."""

    def mock_get_num(self, criteria):
        assert criteria.state == "CA"
        return 17

    monkeypatch.setattr(college_model.CollegeModel, "get_num_colleges", mock_get_num)

    result = CollegeService.get_num_colleges(FilterCollegesRequest(state="CA"))

    assert result == 17


def test_compare_colleges_preserves_order_and_deduplicates(monkeypatch):
    def mock_by_slugs(self, slugs):
        assert slugs == ["stanford", "uw"]
        return [
            {
                "slug": "uw",
                "name": "UW",
                "city": "Seattle",
                "state": "WA",
                "a11y_overall": 4.0,
                "num_reviews": 15,
            },
            {
                "slug": "stanford",
                "name": "Stanford",
                "city": "Stanford",
                "state": "CA",
                "a11y_overall": 4.8,
                "num_reviews": 15,
            },
        ]

    monkeypatch.setattr(
        college_model.CollegeModel, "get_colleges_by_slugs", mock_by_slugs
    )

    results = CollegeService.compare_colleges(["stanford", "uw", "stanford"])
    assert [c["slug"] for c in results] == ["stanford", "uw"]
    assert results[0]["ratings"]["a11y_overall"] == 4.8


CHECKED = "2019-01-01T12:00:00+00:00"


@pytest.mark.parametrize(
    "manual, update, fields",
    [
        (None, None, ["dso_email", "dso_phone"]),
        ({"data": {"dso_phone": "2"}}, None, ["dso_email"]),
        (None, {"dso_email": None}, ["dso_phone"]),
    ],
)
def test_sources_say_when_data_was_checked(monkeypatch, manual, update, fields):
    rows = {
        "scorecard": {"collected_at": CHECKED},
        "census": None,
        "cedar": {
            "data": {"dso_phone": "1", "dso_email": "a@example.edu"},
            "source_url": "https://www.cedardatabase.org/institution/a",
            "collected_at": CHECKED,
        },
        "manual": manual,
    }
    model = college_model.CollegeModel
    monkeypatch.setattr(model, "get_college_sources", lambda self, slug: rows)
    updates = [{"data": update, "provided_at": "2027-01-01"}] if update else []
    monkeypatch.setattr(
        CollegeAccessModel, "get_updates", lambda self, slug, limit: updates
    )
    sources = CollegeService._get_sources("a")
    assert sources["scorecard"] == {"checked_at": CHECKED}
    assert "census" not in sources
    # Newer details are not CeDaR's, even if the college cleared them
    assert sources["cedar"]["fields"] == fields
    assert sources["cedar"]["checked_at"] == CHECKED
    assert ("college" in sources) == bool(update)


def test_a_college_still_loads_without_its_sources(monkeypatch):
    def fail(self, slug):
        raise RuntimeError("no table")

    monkeypatch.setattr(college_model.CollegeModel, "get_college_sources", fail)
    assert CollegeService._get_sources("a") == {}


def test_apply_base_filters_supports_institutional_cedar_and_min_a11y():
    calls = []

    class FakeNot:
        def __init__(self, parent):
            self.parent = parent

        def is_(self, col, val):
            calls.append(("not.is_", col, val))
            return self.parent

    class FakeQuery:
        @property
        def not_(self):
            return FakeNot(self)

        def eq(self, col, val):
            calls.append(("eq", col, val))
            return self

        def gte(self, col, val):
            calls.append(("gte", col, val))
            return self

        def lte(self, col, val):
            calls.append(("lte", col, val))
            return self

        def lt(self, col, val):
            calls.append(("lt", col, val))
            return self

        def in_(self, col, val):
            calls.append(("in_", col, val))
            return self

        def ilike(self, col, val):
            calls.append(("ilike", col, val))
            return self

        def or_(self, expr):
            calls.append(("or_", expr))
            return self

    criteria = FilterCollegesRequest(
        state="WA",
        has_detailed_info=True,
        school_type="4-year",
        school_ownership="Public",
        campus_size="medium",
        has_disability_cultural_center=True,
        has_deaf_culture_center=True,
        has_asl_program=True,
        has_disability_studies_program=True,
        has_deaf_studies_program=True,
        has_braille_courses=True,
        has_autism_program=True,
        has_disability_coaching=True,
        accommodations="interpreters,housing,unknown_key",
        services="mentoring,equipment_repair",
        counseling="long_term,crisis_line",
        campus_services="on_campus_housing,distance_courses",
        terrain="flat_or_gentle",
        min_transit=50,
        min_walkability=70,
        good_air_quality=True,
        has_sidewalk_map=True,
        min_a11y=3.5,
        min_safety=4.0,
        min_inclusivity=3.0,
    )
    college_model.CollegeModel._apply_base_filters(FakeQuery(), criteria)

    assert ("eq", "state", "WA") in calls
    assert ("not.is_", "accessibility_info", "null") in calls
    assert ("eq", "university_summary->>school_type", "4-year") in calls
    assert ("eq", "university_summary->>school_ownership", "Public") in calls
    assert ("gte", "university_summary->total_enrollment", 5000) in calls
    assert ("lt", "university_summary->total_enrollment", 15000) in calls
    assert (
        "or_",
        "dcc.eq.true,accessibility_info->>has_disability_cultural_center.eq.true",
    ) in calls
    assert ("eq", "accessibility_info->>has_deaf_culture_center", "true") in calls
    assert ("eq", "accessibility_info->>has_asl_program", "true") in calls
    assert (
        "eq",
        "accessibility_info->>has_disability_studies_program",
        "true",
    ) in calls
    assert ("eq", "accessibility_info->>has_deaf_studies_program", "true") in calls
    assert ("eq", "accessibility_info->>has_braille_courses", "true") in calls
    assert ("eq", "accessibility_info->>has_autism_program", "true") in calls
    assert ("eq", "accessibility_info->>has_disability_coaching", "true") in calls
    assert (
        "ilike",
        "accessibility_info->>accommodations_provided",
        "%Sign language interpreters%",
    ) in calls
    assert (
        "ilike",
        "accessibility_info->>accommodations_provided",
        "%Accommodations in residence halls%",
    ) in calls
    assert (
        "ilike",
        "accessibility_info->>disability_services",
        "%Mentoring for students with disabilities%",
    ) in calls
    assert (
        "ilike",
        "accessibility_info->>disability_services",
        "%Repair services%",
    ) in calls
    assert (
        "ilike",
        "accessibility_info->>counseling_services",
        "%Long-term counseling%",
    ) in calls
    assert (
        "ilike",
        "accessibility_info->>counseling_services",
        "%24/7 Mental health hotline%",
    ) in calls
    assert (
        "eq",
        "accessibility_info->ipeds_ic->>offers_on_campus_housing",
        "true",
    ) in calls
    assert (
        "eq",
        "accessibility_info->ipeds_ic->>offers_distance_courses",
        "true",
    ) in calls
    assert (
        "in_",
        "accessibility_info->city_overview->terrain->>hilliness_label",
        ["Mostly flat", "Gentle slopes"],
    ) in calls
    assert (
        "gte",
        "accessibility_info->city_overview->transit_accessibility->overall_score",
        50,
    ) in calls
    assert (
        "gte",
        "accessibility_info->city_overview->walkability->walk_score",
        70,
    ) in calls
    assert (
        "lte",
        "accessibility_info->city_overview->air_quality->median_aqi",
        50,
    ) in calls
    assert (
        "not.is_",
        "accessibility_info->city_overview->sidewalk_maps",
        "null",
    ) in calls
    assert ("gte", "a11y_overall", 3.5) in calls
    assert ("gte", "safety_overall", 4.0) in calls
    assert ("gte", "inclusivity_overall", 3.0) in calls


@pytest.mark.parametrize(
    "sort_by, expected_order",
    [
        ("a11y_high_low", ("a11y_overall", True, False)),
        ("safety_high_low", ("safety_overall", True, False)),
        ("inclusivity_high_low", ("inclusivity_overall", True, False)),
        ("most_reviewed", ("num_reviews", True, False)),
        (
            "disabled_pct_high_low",
            (
                "accessibility_info->ipeds_ic->disabled_undergrad_pct",
                True,
                False,
            ),
        ),
        (
            "dhh_community_high_low",
            (
                "accessibility_info->city_overview->dhh_community->young_adult_dhh_count",
                True,
                False,
            ),
        ),
        (
            "transit_high_low",
            (
                "accessibility_info->city_overview->transit_accessibility->overall_score",
                True,
                False,
            ),
        ),
        (
            "walkability_high_low",
            (
                "accessibility_info->city_overview->walkability->walk_score",
                True,
                False,
            ),
        ),
        (
            "flattest_campus",
            (
                "accessibility_info->city_overview->terrain->avg_grade_percent",
                False,
                False,
            ),
        ),
        (
            "air_quality_best",
            (
                "accessibility_info->city_overview->air_quality->median_aqi",
                False,
                False,
            ),
        ),
        (
            "grad_rate_high_low",
            (
                "university_summary->student_demographics->completion_rate",
                True,
                False,
            ),
        ),
        (
            "first_gen_high_low",
            (
                "university_summary->student_demographics->first_generation_percentage",
                True,
                False,
            ),
        ),
        ("alphabetical", ("name", False, None)),
        ("alphabetical_desc", ("name", True, None)),
        ("enrollment_high_low", ("university_summary->total_enrollment", True, False)),
        ("enrollment_low_high", ("university_summary->total_enrollment", False, False)),
    ],
)
def test_filter_colleges_ranking_orders(monkeypatch, sort_by, expected_order):
    orders = []

    class FakeQuery:
        def select(self, *_args, **_kwargs):
            return self

        def order(self, col, desc=False, nullsfirst=None):
            orders.append((col, desc, nullsfirst))
            return self

        def range(self, *_args, **_kwargs):
            return self

        def execute(self):
            return type("Resp", (), {"data": []})()

    class FakeSupabase:
        def table(self, _name):
            return FakeQuery()

    monkeypatch.setattr(college_model, "get_supabase", lambda: FakeSupabase())
    college_model.CollegeModel().filter_colleges(FilterCollegesRequest(sort_by=sort_by))

    assert orders[0] == expected_order
    assert orders[-1] == ("slug", False, None)


def test_filter_colleges_ranks_by_state_trans_safety_with_negatives_and_nulls_last(
    monkeypatch,
):
    """trans_safety_high_low orders states by MAP score descending (including negative
    scores), puts unknown states last, and preserves deterministic tie-breaking."""
    state_rows = [
        {"state": "WA", "data": {"map_score": 41.5}},
        {"state": "TX", "data": {"map_score": -12.0}},
        {"state": "OH", "data": {"map_score": 0.0}},
    ]
    college_rows = [
        {"slug": "unknown-u", "state": "PR", "name": "Unknown U"},
        {"slug": "tx-u", "state": "TX", "name": "Texas U"},
        {"slug": "wa-a", "state": "WA", "name": "WA Alpha"},
        {"slug": "wa-b", "state": "WA", "name": "WA Beta"},
        {"slug": "oh-u", "state": "OH", "name": "Ohio U"},
    ]
    full_by_slug = {row["slug"]: row for row in college_rows}

    class FakeCollegesQuery:
        def select(self, *_args, **_kwargs):
            return self

        def order(self, *_args, **_kwargs):
            return self

        def range(self, start, _stop):
            self._start = start
            return self

        def execute(self):
            data = (
                [{"slug": r["slug"], "state": r["state"]} for r in college_rows]
                if getattr(self, "_start", 0) == 0
                else []
            )
            return type("Resp", (), {"data": data})()

    class FakeSupabase:
        def table(self, _name):
            return FakeCollegesQuery()

    monkeypatch.setattr(college_model, "get_supabase", lambda: FakeSupabase())
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_all_state_trans_safety",
        lambda self: state_rows,
    )
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_colleges_by_slugs",
        lambda self, slugs: [full_by_slug[s] for s in reversed(slugs)],
    )

    page1 = college_model.CollegeModel().filter_colleges(
        FilterCollegesRequest(sort_by="trans_safety_high_low", page=1, limit=3)
    )
    page2 = college_model.CollegeModel().filter_colleges(
        FilterCollegesRequest(sort_by="trans_safety_high_low", page=2, limit=3)
    )

    assert [c["slug"] for c in page1] == ["wa-a", "wa-b", "oh-u"]
    assert [c["slug"] for c in page2] == ["tx-u", "unknown-u"]
