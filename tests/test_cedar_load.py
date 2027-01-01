from datetime import date

from scripts.cedar.load import (
    accepted_match_pairs,
    accepted_matches,
    match_colleges,
    source_row,
)
from scripts.cedar.pages import CedarCollege, parse_page
from scripts.college_sources import BATCH_SIZE, merge_sources, save_source

URL = "https://www.cedardatabase.org/institution/example-college"


def field(name, value, label=""):
    label = f'<div class="field__label">{label}</div>' if label else ""
    return (
        f'<div class="field field--name-field-{name}">{label}'
        f'<div class="field__item">{value}</div></div>'
    )


def table(caption, *rows):
    cells = "".join(
        f'<tr><td class="leftTable">{what}</td><td><img src="x.png"><br>'
        f'<span class="iconLegend">{level}</span></td></tr>'
        for what, level in rows
    )
    return f"<table><caption>{caption}</caption>{cells}</table>"


OFFICE = (
    field("col-u-city", "Gadsden, ")
    + field("college-university-state", "&nbsp;Alabama&nbsp;")
    + field("disability-office-phone", "256.549.8462<a href='#'></a>", "Office phone")
    + field("disability-office-email-ad", "ds@example.edu", "Office email")
    + field("disability-office-website", '<a href="https://e.edu/ds">Link</a>', "Web")
)
DETAIL = f"""<html><head><title>Example College | CeDaR</title>
<link rel="canonical" href="{URL}"></head><body>
<article class="node node--type-cedar-record">{OFFICE}
{field("name-of-contact", "Private Person")}
{table("Academic accommodations", ("Test accomodations", "Commonly provided"),
       ("Scribes", "Provided occasionally"), ("CART", "Not provided"))}
{table("Campus access", ("Library", "Completely accessible"),
       ("Residence halls", "Not applicable"), ("Gym", "Partially accessible"))}
<div class="field--name-field-courses-or-degree-programs"><ul>
<li>American Sign Language courses or degree programs</li></ul></div>
<div class="field--name-field__types-of-counseling-and-p"><ul>
<li>Crisis team(s)</li><li>Group therapy</li></ul></div>
</article></body></html>"""


def row(slug="example", name="Example College", city="Gadsden", state="AL", **extra):
    return {"slug": slug, "id": 1, "name": name, "city": city, "state": state, **extra}


def cedar(url=URL, name="Example College", city="Gadsden", state="AL", **info):
    return CedarCollege(url, name, city, state, accessibility_info=info)


def test_reads_a_college_page():
    [college] = parse_page(DETAIL)
    assert (college.url, college.name) == (URL, "Example College")
    assert (college.city, college.state) == ("Gadsden", "AL")
    assert college.has_details
    assert college.accessibility_info == {
        "dso_phone": "256.549.8462",
        "dso_email": "ds@example.edu",
        "dso_url": "https://e.edu/ds",
        "accommodations_provided": [
            "Test accommodations",
            "Scribes (provided occasionally)",
        ],
        "campus_accessibility_notes": (
            "Completely accessible: Library. Partially accessible: Gym."
        ),
        "counseling_services": "Crisis team(s); Group therapy",
        "has_asl_program": True,
    }


def test_extracts_specialized_programs_services_and_courses():
    html = f"""<html><head><title>Rich College | CeDaR</title>
    <link rel="canonical" href="{URL}"></head><body>
    <article class="node node--type-cedar-record">{OFFICE}
    <div class="field--name-field-courses-or-degree-programs"><ul>
      <li>Deaf studies courses or degree programs</li>
      <li>Braille courses</li>
    </ul></div>
    <div class="field--name-field-disability-related-program"><ul>
      <li>Specialized programs or courses for students with autism</li>
      <li>Specialized programs or courses for students with learning disabilities and/or ADHD</li>
      <li>No additional specialized programs are offered at this institution</li>
    </ul></div>
    <div class="field--name-field-disability-related-service"><ul>
      <li>Coaching services for students with disabilities</li>
      <li>Tutoring specifically for students with disabilities</li>
      <li>Testing to provide documentation of a disability (e.g., for diagnosis of learning disability)</li>
    </ul></div>
    </article></body></html>"""

    [college] = parse_page(html)
    info = college.accessibility_info
    assert info["has_deaf_studies_program"] is True
    assert info["has_braille_courses"] is True
    assert info["has_autism_program"] is True
    assert info["has_ld_adhd_program"] is True
    assert "has_deaf_hoh_program" not in info
    assert info["has_disability_coaching"] is True
    assert info["has_disability_tutoring"] is True
    assert info["has_disability_testing"] is True
    assert len(info["specialized_programs"]) == 2
    assert len(info["disability_services"]) == 3


def test_reads_every_college_on_a_list():
    item = (
        '<article class="node node--type-cedar-record"><h2 class="node__title">'
        '<a href="https://www.cedardatabase.org{}">{}</a></h2>' + OFFICE + "</article>"
    )
    page = item.format("/institution/a", "A") + item.format(
        "/index.php/institution/b", "B"
    )
    colleges = parse_page(page)
    assert [(c.name, c.url[-14:]) for c in colleges] == [
        ("A", "/institution/a"),
        ("B", "/institution/b"),
    ]
    assert not colleges[0].has_details


def test_ignores_pages_without_colleges():
    assert parse_page("<article class='node--type-page'>About</article>") == []


def test_matches_the_right_campus_and_never_another_state():
    rows = [
        row("main", "Example University-Main Campus", "Gadsden"),
        row("branch", "Example University-Branch Campus", "Mobile"),
        row("other", "Example College", "Gadsden", "WA"),
    ]
    [match] = match_colleges(
        [cedar(name="Example University-Branch Campus", city="Mobile")], rows
    )
    assert (match.status, match.college_slug) == ("auto_accepted", "branch")
    [match] = match_colleges([cedar(state="OR")], rows)
    assert match.status == "unmatched"


def test_leaves_out_two_records_claiming_one_college():
    rows = [row()]
    matches = match_colleges([cedar(), cedar(url=URL + "-0")], rows)
    assert accepted_matches(matches, {}) == {}


def test_approved_matches_are_used():
    assert accepted_matches([], {URL: "example"}) == {URL: "example"}


def test_one_cedar_record_can_match_multiple_college_variations():
    pairs = accepted_match_pairs([], {URL: ["campus-a", "campus-b"]})
    assert pairs == [(URL, "campus-a"), (URL, "campus-b")]
    # Two different CeDaR URLs claiming the same slug are still excluded
    conflict = accepted_match_pairs([], {URL: ["campus-a"], URL + "-2": ["campus-a"]})
    assert conflict == []


class FakeSupabase:
    def __init__(self):
        self.calls = []

    def table(self, name):
        self.name = name
        return self

    def upsert(self, rows):
        self.calls.append((self.name, len(rows)))
        return self

    def rpc(self, name, args):
        self.calls.append((name, args))
        return self

    def execute(self):
        self.data = 3
        return self


def test_saves_in_batches_to_the_cedar_table_then_merges(monkeypatch):
    monkeypatch.setenv("USE_TEST_TABLES", "true")
    rows = [
        source_row(str(i), cedar(dso_phone="1"), date(2019, 1, 1))
        for i in range(BATCH_SIZE + 1)
    ]
    assert rows[0]["data"] == {"dso_phone": "1"} and rows[0]["source_url"] == URL
    assert rows[0]["collected_at"].startswith("2019-01-01")
    supabase = FakeSupabase()
    save_source(supabase, "cedar", rows)
    assert merge_sources(supabase) == 3
    assert supabase.calls == [
        ("test_college_cedar", BATCH_SIZE),
        ("test_college_cedar", 1),
        ("merge_college_sources", {"use_test_tables": True}),
    ]
