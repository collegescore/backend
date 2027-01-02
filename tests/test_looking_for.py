"""Sorting by what someone looks for, without a database"""

import pytest

from app.models import college_model
from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest

ROWS = [
    {"slug": "a-none", "info": None, "dcc": None},
    {"slug": "b-no", "info": {"has_asl_program": "false"}, "dcc": False},
    {"slug": "c-asl", "info": {"has_asl_program": "true"}, "dcc": None},
    {"slug": "d-center", "info": {}, "dcc": True},
    {"slug": "e-both", "info": {"has_asl_program": "true"}, "dcc": True},
]


class FakeTable:
    """Keeps the rows that match, as Supabase would. Rows are in order already."""

    def __init__(self):
        self.rows = [
            {
                "slug": row["slug"],
                "dcc": row["dcc"],
                **{
                    flag: (row["info"] or {}).get(flag)
                    for flag in college_model.INFO_FLAGS
                },
            }
            for row in ROWS
        ]

    def table(self, _name):
        return FakeTable()

    def select(self, _columns):
        return self

    def order(self, *_args, **_options):
        return self

    def or_(self, text):
        def passes(row, test):
            field, how, value = test.removeprefix("accessibility_info->>").split(".")
            actual = row[field]
            if how == "is":
                return actual is None
            if actual is None:
                return False  # As in SQL, even for "neq"
            return (str(actual).lower() == value) == (how == "eq")

        tests = text.split(",")
        self.rows = [r for r in self.rows if any(passes(r, t) for t in tests)]
        return self

    def in_(self, field, values):
        self.rows = [row for row in self.rows if row[field] in values]
        return self

    def range(self, start, stop):
        assert 0 <= start <= stop
        self.rows = self.rows[start : stop + 1]
        return self

    def execute(self):
        self.data = self.rows
        return self


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setattr(college_model, "get_supabase", FakeTable)

    def get(
        number, limit, looking_for="has_disability_cultural_center,has_asl_program"
    ):
        criteria = FilterCollegesRequest(
            sort_by="looking_for", looking_for=looking_for, page=number, limit=limit
        )
        return [c["slug"] for c in CollegeModel().filter_colleges(criteria)]

    return get


def test_the_most_matches_come_first_and_nothing_is_hidden(page):
    assert page(1, 10) == ["e-both", "c-asl", "d-center", "a-none", "b-no"]


@pytest.mark.parametrize("limit", [1, 2, 3, 4])
def test_pages_have_every_college_once(page, limit):
    pages = [slug for number in range(1, 7) for slug in page(number, limit)]
    assert pages == page(1, 10)


@pytest.mark.parametrize("looking_for", ["", "bad", "slug.eq.a,num_reviews.gte.1"])
def test_only_known_programs_reach_the_filter(page, looking_for):
    assert page(1, 10, looking_for) == [row["slug"] for row in ROWS]
