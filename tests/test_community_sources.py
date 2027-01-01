import sys
from pathlib import Path

import pytest

from scripts import community_parsers as cp
from scripts import community_sources as cs


def test_build_dcc_rows_validates_and_parses():
    rows = cs.build_dcc_rows(
        [
            {
                "slug": "uw-seattle",
                "name": "UW Disability Cultural Center",
                "url": "https://depts.washington.edu/dcc/",
                "established_year": "2020",
                "as_of": "2027-01-01",
            }
        ]
    )
    assert len(rows) == 1
    assert rows[0]["college_slug"] == "uw-seattle"
    assert rows[0]["data"] == {
        "name": "UW Disability Cultural Center",
        "website": "https://depts.washington.edu/dcc/",
        "established_year": 2020,
    }
    assert rows[0]["source_url"] == cs.UIC_DCC_URL

    with pytest.raises(ValueError, match="duplicate slug"):
        cs.build_dcc_rows(
            [
                {"slug": "a", "name": "One", "url": "", "as_of": "2027-01-01"},
                {"slug": "a", "name": "Two", "url": "", "as_of": "2027-01-01"},
            ]
        )


def test_build_dream_and_sds_and_nfb_group_multiple_entries():
    dream = cs.build_dream_rows(
        [
            {
                "slug": "uw-seattle",
                "group_name": "D Center Student Union",
                "kind": "chapter",
                "url": "https://example.edu/dsu",
                "as_of": "2026-11-01",
            },
            {
                "slug": "uw-seattle",
                "group_name": "Neurodiversity Club",
                "kind": "student_group",
                "url": "",
                "as_of": "2027-01-01",
            },
        ]
    )
    assert len(dream) == 1
    assert len(dream[0]["data"]["groups"]) == 2
    assert dream[0]["collected_at"].startswith("2027-01-01")

    sds = cs.build_sds_rows(
        [
            {
                "slug": "uw-seattle",
                "program_name": "Disability Studies BA & Minor",
                "level": "undergraduate",
                "focus": "critical",
                "url": "https://disabilitystudies.washington.edu/",
                "as_of": "2027-01-01",
            }
        ]
    )
    assert sds[0]["data"]["programs"][0]["focus"] == "critical"

    nfb = cs.build_nfb_case_rows(
        [
            {
                "slug": "duke-university",
                "year": "2020",
                "status": "settled",
                "topic": "Accessible course materials",
                "summary": "Settlement to overhaul alternative format policies.",
                "url": "https://nfb.org/about-us/press-room/duke-settlement",
                "as_of": "2027-01-01",
            },
            {
                "slug": "duke-university",
                "year": "2024",
                "status": "active",
                "topic": "LMS accessibility",
                "summary": "Follow-up review of digital learning tools.",
                "url": "https://nfb.org/about-us/press-room/duke-2024",
                "as_of": "2027-01-01",
            },
        ]
    )
    assert [c["year"] for c in nfb[0]["data"]["cases"]] == [2024, 2020]


def test_load_folder_and_unknown_slugs(tmp_path: Path):
    (tmp_path / "dcc_centers.csv").write_text(
        "slug,name,url,established_year,as_of\n"
        "uw-seattle,D Center,https://example.edu,2013,2027-01-01\n"
        "missing-u,Center,,2020,2027-01-01\n",
        encoding="utf-8",
    )
    loaded = cs.load_folder(tmp_path)
    assert list(loaded) == ["dcc"]
    assert cs.unknown_slugs(loaded, {"uw-seattle"}) == {"dcc": ["missing-u"]}


def test_real_tables_requires_confirmation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("USE_TEST_TABLES", "false")
    monkeypatch.setattr(sys, "argv", ["community_sources", str(tmp_path), "--apply"])
    monkeypatch.setattr(
        cs, "get_supabase", lambda: pytest.fail("connected to Supabase")
    )
    with pytest.raises(SystemExit):
        cs.main()


def test_parse_uic_dcc_dream_and_nfb_html():
    dcc_html = """
    <section>
      <h2>Confirmed Disability Cultural Centers in U.S. Higher Education</h2>
      <div class="component-accordion__content">
        <h3>Syracuse University</h3>
        <p>Main Website: <a href="https://ese.syr.edu/dcc">Syracuse DCC</a>. Established in 2011.</p>
      </div>
    </section>
    """
    dcc = cp.parse_uic_dcc_html(dcc_html)
    assert len(dcc) == 1
    assert dcc[0].college_name == "Syracuse University"
    assert dcc[0].fields["name"] == "Syracuse DCC"
    assert dcc[0].fields["url"] == "https://ese.syr.edu/dcc"
    assert dcc[0].fields["established_year"] == "2011"

    dream_html = """
    <h2>DREAM Chapters by College (alphabetical)</h2>
    <div class="paragraph">
      <strong>Bucknell University (PA)</strong><br>
      <span>DREAM at Bucknell</span>
      <ul><li>email: a@bucknell.edu</li><li><a href="https://example.edu/dream">Site</a></li></ul>
    </div>
    <h2>DREAM Affiliates</h2>
    <div class="paragraph">
      <strong>Berry College (GA)</strong><br>
      <span>Coalition for Disability Rights</span>
      <ul><li>email: b@berry.edu</li></ul>
    </div>
    """
    dream = cp.parse_dream_html(dream_html)
    assert len(dream) == 2
    assert dream[0].college_name == "Bucknell University"
    assert dream[0].state == "PA"
    assert dream[0].fields["kind"] == "chapter"
    assert dream[0].fields["url"] == "https://example.edu/dream"
    assert dream[1].fields["kind"] == "affiliate"

    nfb_html = """
    <div>
      <h2>Education</h2>
      <h3>Duke University</h3>
      <ul>
        <li>December 10, 2021, <a href="https://nfb.org/duke">Duke Settlement Agreement</a></li>
      </ul>
      <h3>Seattle Public Schools</h3>
      <ul>
        <li>June 1, 2022, <a href="https://nfb.org/k12">K-12 Filing</a></li>
      </ul>
      <h2>Employment</h2>
    </div>
    """
    nfb = cp.parse_nfb_html(nfb_html)
    assert len(nfb) == 1
    assert nfb[0].college_name == "Duke University"
    assert nfb[0].fields["year"] == 2021
    assert nfb[0].fields["status"] == "settled"
    assert nfb[0].fields["url"] == "https://nfb.org/duke"


def test_match_records_to_colleges_without_state_uses_domain_and_name():
    colleges = [
        {
            "id": 209807,
            "slug": "portland-state-university",
            "name": "Portland State University",
            "city": "Portland",
            "state": "OR",
            "inst_url": None,
            "university_summary": {"website_url": "https://www.pdx.edu/"},
        },
        {
            "id": 196413,
            "slug": "syracuse-university",
            "name": "Syracuse University",
            "city": "Syracuse",
            "state": "NY",
            "inst_url": "https://www.syracuse.edu/",
        },
        {
            "id": 211291,
            "slug": "bucknell-university",
            "name": "Bucknell University",
            "city": "Lewisburg",
            "state": "PA",
            "inst_url": "https://www.bucknell.edu/",
        },
    ]
    records = [
        cp.ParsedRecord(
            college_name="Portland State University",
            state="",
            website_hint="https://www.pdx.edu/disability-cultural-center",
            fields={"name": "PSU DCC"},
        ),
        cp.ParsedRecord(
            college_name="Syracuse University",
            state="",
            website_hint="https://dcc.syracuse.edu/",
            fields={"name": "Syracuse DCC"},
        ),
        cp.ParsedRecord(
            college_name="Bucknell University",
            state="PA",
            website_hint="",
            fields={"group_name": "DREAM at Bucknell"},
        ),
    ]
    matched = cp.match_records_to_colleges(records, colleges)
    assert [(slug, note) for _, slug, note in matched] == [
        ("portland-state-university", ""),
        ("syracuse-university", ""),
        ("bucknell-university", ""),
    ]


def test_semicolon_separated_slugs_expand_to_multiple_colleges():
    rows = cs.build_dream_rows(
        [
            {
                "slug": "scripps-college-claremont-ca; pomona-college-claremont-ca",
                "group_name": "5C DIDA",
                "kind": "affiliate",
                "url": "https://www.cuc.claremont.edu/sdrc/student-organizations/",
                "as_of": "2027-01-01",
            }
        ]
    )
    assert [r["college_slug"] for r in rows] == [
        "pomona-college-claremont-ca",
        "scripps-college-claremont-ca",
    ]
    assert all(r["data"]["groups"][0]["name"] == "5C DIDA" for r in rows)
