import pytest

from app.models import college_model
from app.models.college_model import CollegeModel, search_words
from app.schemas.college_schema import FilterCollegesRequest

COLLEGES = [
    ("antioch-seattle", "Antioch University-Seattle", "Seattle", "WA"),
    ("bryant", "Bryant & Stratton College-Wauwatosa", "Wauwatosa", "WI"),
    ("central", "Central Washington University", "Ellensburg", "WA"),
    ("st-johns", "St. John's University-New York", "Queens", "NY"),
    ("uw-bothell", "University of Washington-Bothell Campus", "Bothell", "WA"),
    ("uw-seattle", "University of Washington-Seattle Campus", "Seattle", "WA"),
    ("wsu", "Washington State University", "Pullman", "WA"),
]
SIZES = {"central": 9000, "uw-bothell": 6000, "uw-seattle": 50000, "wsu": 27000}
ROWS = [
    {**dict(zip(("slug", "name", "city", "state"), c)), "size": SIZES.get(c[0])}
    for c in COLLEGES
]


class FakeTable:
    """Does what the database does with the filters that a search uses"""

    filters: list[str] = []

    def __init__(self):
        self.rows = [dict(row) for row in ROWS]

    def table(self, _name):
        return FakeTable()

    def select(self, _columns):
        return self

    def order(self, _column, **_options):
        return self

    def or_(self, text):
        FakeTable.filters.append(text)
        parts = [part.split(".ilike.") for part in text.split(",")]
        self.rows = [
            row
            for row in self.rows
            if any(value.strip("%") in row[field].lower() for field, value in parts)
        ]
        return self

    def eq(self, field, value):
        self.rows = [row for row in self.rows if row[field] == value]
        return self

    def in_(self, field, values):
        self.rows = [row for row in self.rows if row[field] in values]
        return self

    def limit(self, _count):
        return self

    def execute(self):
        self.data = self.rows
        return self


@pytest.fixture
def search(monkeypatch):
    FakeTable.filters = []
    monkeypatch.setattr(college_model, "get_supabase", FakeTable)
    return lambda text, limit=10: [
        row["slug"] for row in CollegeModel().search_colleges(text, limit)
    ]


@pytest.mark.parametrize(
    "text",
    ["washington seattle", "Seattle, Washington", "university washington in seattle"],
)
def test_words_can_be_in_any_order(search, text):
    assert search(text) == ["uw-seattle"]


def test_words_can_come_from_the_name_city_and_state(search):
    assert search("central ellensburg wa") == ["central"]


def test_the_closest_matches_come_first_then_the_biggest(search):
    assert search("university of washington") == [
        "uw-seattle",
        "uw-bothell",
        "wsu",
        "central",
    ]
    assert search("washington") == ["uw-seattle", "wsu", "central", "uw-bothell"]
    assert search("washington", 1) == ["uw-seattle"]
    # An exact name is first, however small. A size can be missing.
    assert search("antioch university seattle") == ["antioch-seattle"]
    assert search("seattle") == ["uw-seattle", "antioch-seattle"]


def test_punctuation_does_not_matter(search):
    assert search("st johns") == ["st-johns"]
    assert search("St. John's") == ["st-johns"]


def test_a_search_cannot_add_its_own_filter(search):
    attack = "zzqq%,num_reviews.gte.1,name.ilike.%zzqq"
    assert search(attack) == []
    for text in FakeTable.filters:
        assert [part.split(".")[0] for part in text.split(",")] == [
            "name",
            "city",
            "state",
        ]
    assert search_words("a_b%(c),d.e") == ["a", "b", "c", "d", "e"]


def test_a_search_with_no_letters_finds_nothing(search):
    assert search("%_,()") == []
    assert FakeTable.filters == []


@pytest.mark.parametrize(
    "criteria, expected",
    [
        ({"q": "washington seattle"}, ["uw-seattle"]),
        ({"q": "university", "state": "NY"}, ["st-johns"]),
        ({"q": " "}, [row["slug"] for row in ROWS]),
        ({"q": "%"}, []),
    ],
)
def test_the_filters_can_include_a_search(search, criteria, expected):
    query = CollegeModel._apply_base_filters(
        FakeTable(), FilterCollegesRequest(**criteria)
    )
    assert [row["slug"] for row in query.rows] == expected
