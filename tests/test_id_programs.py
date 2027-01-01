from datetime import date

import pytest

from app.models import college_model
from app.services.college_service import CollegeService
from scripts import id_programs, thinkcollege
from scripts.college_sources import remove_others

PAGE = """<h2>Understanding CTP Programs</h2><h3>Good To Know</h3>
<h2><span>CTP Programs Approved To Participate in the Federal Student Aid Programs*</span></h2>
<h2><span>Alabama</span></h2>
<h3><span>Alabama A&amp;M</span></h3><p>Normal, Alabama</p>
<h2>Kentucky</h2>
<h3>Owensboro College</h3><p>Owensboro College</p>
<h2>Ohio</h2>
<h3>Western Kentucky University</h3><p>Bowling Green, Ohio</p>
<p>*As of July 9, 2025</p><h3>Additional Links</h3>"""
LISTED = {
    ("Alabama A&M", "AL"): "Normal",
    ("Owensboro College", "KY"): "",
    ("Western Kentucky University", "OH"): "Bowling Green",
}


def test_reads_the_list_and_its_date():
    assert id_programs.read_ctp_page(PAGE) == (date(2025, 7, 9), LISTED)


@pytest.mark.parametrize(
    "page", ["", PAGE.replace("As of", "On"), PAGE.replace("Ohio</h2>", "Other</h2>")]
)
def test_refuses_a_page_it_does_not_understand(page):
    with pytest.raises(ValueError):
        id_programs.read_ctp_page(page)


def test_finds_the_list_among_other_saved_pages(tmp_path):
    (tmp_path / "think-college.html").write_text("<h1>College Programs</h1>")
    with pytest.raises(ValueError):
        id_programs.find_ctp_page(tmp_path)
    (tmp_path / "ctp.html").write_text(PAGE)
    assert id_programs.find_ctp_page(tmp_path) == PAGE
    (tmp_path / "older.html").write_text(PAGE)
    with pytest.raises(ValueError):
        id_programs.find_ctp_page(tmp_path)


def test_new_colleges_need_a_match_before_anything_is_saved():
    matches = [
        {"ctp_name": "Alabama A&M", "ctp_state": "AL", "slug": "aamu"},
        {"ctp_name": "Owensboro College", "ctp_state": "KY", "slug": ""},
        {"ctp_name": "No longer listed", "ctp_state": "AL", "slug": "old"},
    ]
    rows, unmatched = id_programs.ctp_rows(date(2025, 7, 9), LISTED, matches)
    assert [row["college_slug"] for row in rows] == ["aamu"]
    assert rows[0]["collected_at"] == "2025-07-09T12:00:00+00:00"
    assert [name for name, _ in unmatched] == [
        "Owensboro College",
        "Western Kentucky University",
    ]


def test_finds_wrong_and_repeated_slugs():
    rows = [{"college_slug": slug} for slug in ("a", "a", "typo")]
    assert id_programs.find_problems("CTP", rows, {"a"}) == [
        "CTP: no college has the slug typo",
        "CTP: two rows are for a",
    ]


@pytest.mark.parametrize("change", [{"status": "great"}, {"url": "javascript:x"}])
def test_checks_the_ihea_list(change):
    program = {
        "slug": "a",
        "program": "UP",
        "status": "accredited",
        "url": "https://a.edu",
        "as_of": "2025-10-01",
    }
    assert id_programs.ihea_rows([program])[0]["source_url"] == "https://a.edu"
    with pytest.raises(ValueError):
        id_programs.ihea_rows([{**program, **change}])


def test_removes_colleges_that_left_the_list(monkeypatch):
    monkeypatch.setenv("USE_TEST_TABLES", "true")
    deleted = []

    class Table:
        data = [{"college_slug": "a"}, {"college_slug": "b"}]

        def table(self, name):
            assert name == "test_college_ctp"
            return self

        def select(self, _columns):
            return self

        def delete(self):
            return self

        def in_(self, _column, slugs):
            deleted.extend(slugs)
            return self

        def execute(self):
            return self

    assert remove_others(Table(), "ctp", {"a"}) == ["b"]
    assert remove_others(Table(), "ctp", {"a", "b"}) == []
    assert deleted == ["b"]


CHECKED = "2025-10-01T12:00:00+00:00"


def test_a_college_page_says_what_the_lists_say(monkeypatch):
    rows = {
        "ctp": None,
        "ihea": {
            "collected_at": CHECKED,
            "source_url": "https://a.edu",
            "data": {"program": "UP", "status": "accredited"},
        },
    }
    model = college_model.CollegeModel
    monkeypatch.setattr(model, "get_id_program_sources", lambda self, slug: rows)
    assert CollegeService._get_id_programs("a") == {
        "ihea": {
            "checked_at": CHECKED,
            "url": "https://a.edu",
            "program": "UP",
            "status": "accredited",
        }
    }


def test_new_campuses_need_a_parent_and_are_added_once():
    campus = {
        "slug": "a-north-town-nc",
        "new_name": "A - North",
        "new_city": "Town",
        "new_state": "NC",
        "parent_slug": "a",
    }
    old = {"slug": "a", "new_name": ""}
    rows, problems = id_programs.new_campuses(
        [old, campus, campus, {"slug": ""}], {"a"}
    )
    assert problems == []
    assert rows == [
        {
            "slug": "a-north-town-nc",
            "name": "A - North",
            "city": "Town",
            "state": "NC",
            "parent_slug": "a",
        }
    ]
    assert id_programs.new_campuses([campus], {"a", campus["slug"]}) == ([], [])
    for change in ({"parent_slug": "b"}, {"new_city": ""}, {"slug": "A B"}):
        assert id_programs.new_campuses([{**campus, **change}], {"a"})[1]
    other = {**campus, "new_city": "Elsewhere"}
    assert id_programs.new_campuses([campus, other], {"a"})[1]


CARD = """<article class="node node-program-record-card">
<img title="Provides housing" src="x.svg">
<div class="program-search-program-name">
<a href="https://thinkcollege.net/programs/up"><span>UP &amp; Away</span></a></div>
<div class="field--name-field-prog-col-univ-name field__item">Example College</div>
<div class="program-location"><span class="locality">Town</span>,
<span class="administrative-area">NC</span></div>
<a href="https://example.edu/up">Program website</a></article>"""
SAVED = "<!-- saved from url=(0099)https://thinkcollege.net/college-search?fulltext="


def test_reads_think_college_and_says_what_is_missing(tmp_path):
    name = "&schooltype%5BOther%2Ftrade+school%5D=Other%2Ftrade+school"
    (tmp_path / "1.html").write_text(f"{SAVED}{name} -->Displaying 1 - 1 of 3 {CARD}")
    second = CARD.replace("/up", "/two").replace("https://example.edu", "javascript:")
    other = name.replace("+", "%20").replace("%2F", "/")
    (tmp_path / "2.html").write_text(
        f"{SAVED}{other}&page=1 -->Displaying 2 - 2 of 3 {second}"
    )
    (tmp_path / "ctp.html").write_text(PAGE)
    programs, missing, high_school = thinkcollege.read_pages(tmp_path)
    assert high_school is None
    assert len(missing) == 1 and missing[0].startswith("1 of 3 results for")
    up, two = programs.values()
    assert (up.name, up.college, up.city, up.state) == (
        "UP & Away",
        "Example College",
        "Town",
        "NC",
    )
    assert up.website == "https://example.edu/up"
    assert up.housing and not up.financial_aid
    assert two.website == ""

    matches = [
        {"program_url": up.url, "slug": "a"},
        {"program_url": up.url, "slug": "b"},
        {"program_url": two.url, "slug": ""},
    ]
    data = thinkcollege.college_data(programs.values(), matches, [])
    assert data["a"] == data["b"]
    assert [program["name"] for program in data["a"]["programs"]] == ["UP & Away"]
    assert set(data) == {"a", "b"}


def test_the_main_college_says_which_campus_a_program_is_at():
    program = thinkcollege.parse_page(CARD)[0]
    matches = [{"program_url": program.url, "slug": slug} for slug in ("main", "north")]
    known = [
        {"slug": "main", "name": "Main", "parent_slug": None},
        {"slug": "north", "name": "Main - North", "parent_slug": "main"},
        {"slug": "south", "name": "Main - South", "parent_slug": "main"},
    ]
    data = thinkcollege.college_data([program], matches, known)
    assert data["main"]["programs"][0]["campuses"] == [
        {"slug": "north", "name": "Main - North"}
    ]
    assert data["north"]["programs"][0]["campuses"] == []


def test_leaves_out_programs_only_for_high_school_students(tmp_path):
    only = CARD.replace("/up", "/high-school")
    (tmp_path / "1.html").write_text(
        f"{SAVED}&schooltype%5BOther%5D=Other -->Displaying 1 - 2 of 2 {CARD}{only}"
    )
    page = tmp_path / "2.html"
    search = f"{SAVED}&dualenrollment%5BYes%5D=Yes"
    page.write_text(f"{search} -->Displaying 1 - 1 of 2 {CARD}")
    assert thinkcollege.read_pages(tmp_path)[2] is None  # One is missing

    page.write_text(f"{search} -->Displaying 1 - 1 of 1 {CARD}")
    programs, missing, high_school = thinkcollege.read_pages(tmp_path)
    assert list(programs) == ["https://thinkcollege.net/programs/up"]
    assert missing == []
    assert high_school == {"https://thinkcollege.net/programs/high-school"}

    # With another filter too, the results are only some of them
    page.write_text(f"{search}&state%5BNC%5D=NC -->Displaying 1 - 1 of 1 {CARD}")
    assert thinkcollege.read_pages(tmp_path)[2] is None


def test_a_college_page_shows_its_parent_and_loads_without_the_new_tables(monkeypatch):
    def fail(self, slug):
        raise RuntimeError("no table")

    model = college_model.CollegeModel
    monkeypatch.setattr(model, "get_id_program_sources", fail)
    monkeypatch.setattr(
        model,
        "get_college_by_slug",
        lambda self, slug: {"slug": slug, "name": "Branch", "parent_slug": "main"},
    )
    monkeypatch.setattr(
        model,
        "get_colleges_by_slugs",
        lambda self, slugs: [{"slug": "main", "name": "Main"}],
    )
    monkeypatch.setattr(model, "get_child_colleges", lambda self, slug: [])
    dates = {"census": {"checked_at": CHECKED}}
    monkeypatch.setattr(
        CollegeService, "_get_sources", staticmethod(lambda slug: dates)
    )
    college = CollegeService.get_college_by_slug("branch")
    assert college["sources"] == dates
    assert college["parent_college"]["name"] == "Main"
