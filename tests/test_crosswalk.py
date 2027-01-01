from pathlib import Path

from scripts.crosswalk.matcher import (
    CanonicalCollege,
    ExternalRecord,
    build_crosswalk,
    normalize_domain,
    normalize_name,
    write_crosswalk_csv,
)
from scripts.crosswalk.sources import (
    GeoIdentifiers,
    parse_acs_demographics_row,
    parse_acs_dhh_row,
    parse_census_geocoder_response,
    parse_scorecard_school,
)


def test_normalize_domain_and_name():
    assert normalize_domain("https://www.washington.edu/uwdrs/") == "washington.edu"
    assert normalize_domain("spokane.wsu.edu") == "spokane.wsu.edu"
    assert normalize_name("St. Olaf College") == "saint olaf college"
    assert (
        normalize_name("University of Washington-Seattle Campus")
        == "university of washington seattle campus"
    )


def test_crosswalk_matches_domain_and_flags_ambiguous_branch_campuses():
    colleges = [
        CanonicalCollege(
            ipeds_unitid="236948",
            slug="uw-seattle",
            name="University of Washington-Seattle Campus",
            city="Seattle",
            state="WA",
            opeid="00379800",
            website_url="https://www.washington.edu/",
        ),
        CanonicalCollege(
            ipeds_unitid="236939",
            slug="wsu-pullman",
            name="Washington State University",
            city="Pullman",
            state="WA",
            opeid="00380000",
            website_url="https://wsu.edu/",
        ),
        CanonicalCollege(
            ipeds_unitid="236940",
            slug="wsu-spokane",
            name="Washington State University-Spokane Campus",
            city="Spokane",
            state="WA",
            opeid="00380003",
            website_url="https://spokane.wsu.edu/",
        ),
    ]

    externals = [
        # Exact domain match -> auto_accepted
        ExternalRecord(
            external_id="cedar-uw",
            name="University of Washington",
            state="WA",
            website_url="https://washington.edu/drs",
        ),
        # Clery branch campus with parent OPEID + city Spokane -> matches wsu-spokane
        ExternalRecord(
            external_id="clery-wsu-spokane",
            name="Washington State University - Spokane Campus",
            state="WA",
            city="Spokane",
            opeid="00380000",
        ),
        # Cross-state school -> unmatched
        ExternalRecord(
            external_id="cedar-oregon",
            name="University of Oregon",
            state="OR",
            website_url="https://uoregon.edu",
        ),
    ]

    matches = build_crosswalk(colleges, externals)
    by_ext = {m.external_id: m for m in matches}

    assert by_ext["cedar-uw"].ipeds_unitid == "236948"
    assert by_ext["cedar-uw"].status == "auto_accepted"
    assert by_ext["cedar-uw"].match_method == "exact_domain_and_state"

    assert by_ext["clery-wsu-spokane"].ipeds_unitid == "236940"
    assert by_ext["clery-wsu-spokane"].status == "auto_accepted"

    assert by_ext["cedar-oregon"].status == "unmatched"


def test_shared_main_domain_branch_campus_needs_review():
    colleges = [
        CanonicalCollege(
            ipeds_unitid="236948",
            slug="uw-seattle",
            name="University of Washington-Seattle Campus",
            city="Seattle",
            state="WA",
            website_url="https://washington.edu",
        )
    ]
    externals = [
        # Branch campus sharing main campus website but different campus name & city
        ExternalRecord(
            external_id="cedar-uw-bothell",
            name="UW Bothell",
            city="Bothell",
            state="WA",
            website_url="https://www.washington.edu",
        )
    ]
    matches = build_crosswalk(colleges, externals)
    assert matches[0].status == "needs_review"
    assert matches[0].match_method == "shared_domain"


def test_write_crosswalk_csv(tmp_path: Path):
    colleges = [
        CanonicalCollege(
            ipeds_unitid="236948",
            slug="uw-seattle",
            name="University of Washington-Seattle Campus",
            city="Seattle",
            state="WA",
            website_url="https://washington.edu",
        )
    ]
    externals = [
        ExternalRecord(
            external_id="cedar-1",
            name="UW Seattle",
            city="Seattle",
            state="WA",
            website_url="https://www.washington.edu",
        )
    ]
    matches = build_crosswalk(colleges, externals)
    out = tmp_path / "crosswalk.csv"
    write_crosswalk_csv(matches, out)

    text = out.read_text(encoding="utf-8")
    assert "auto_accepted" in text
    assert "236948" in text
    assert "cedar-1" in text


def test_parse_scorecard_and_census_helpers():
    scorecard_raw = {
        "id": 236948,
        "ope8_id": "00379800",
        "location": {"lat": 47.6553, "lon": -122.3035},
        "school": {
            "name": "University of Washington-Seattle Campus",
            "city": "Seattle",
            "state": "WA",
            "school_url": "www.washington.edu",
            "ownership": 1,
            "degrees_awarded": {"predominant": 3},
        },
        "latest": {
            "student": {
                "size": 36000,
                "grad_students": 15000,
                "demographics": {
                    "first_generation": 0.28,
                    "race_ethnicity": {"white": 0.35, "asian": 0.26},
                },
            },
            "completion": {"consumer_rate": 0.84},
        },
    }
    parsed = parse_scorecard_school(scorecard_raw)
    assert parsed["ipeds_unitid"] == "236948"
    assert parsed["university_summary"]["website_url"] == "https://www.washington.edu"
    assert parsed["university_summary"]["school_ownership"] == "Public"
    assert parsed["university_summary"]["undergrad_enrollment"] == 36000
    assert parsed["university_summary"]["total_enrollment"] == 51000
    assert (
        parsed["university_summary"]["student_demographics"]["asian_percentage"] == 26.0
    )
    assert (
        parsed["university_summary"]["student_demographics"]["completion_rate"] == 84.0
    )

    geocoder_raw = {
        "result": {
            "geographies": {
                "Counties": [{"STATE": "53", "COUNTY": "033"}],
                "Incorporated Places": [{"PLACE": "63000", "NAME": "Seattle city"}],
                "Core Based Statistical Areas": [
                    {"CBSA": "42660", "NAME": "Seattle-Tacoma-Bellevue, WA"}
                ],
            }
        }
    }
    geo = parse_census_geocoder_response(geocoder_raw)
    assert geo == GeoIdentifiers(
        state_fips="53",
        county_fips="53033",
        place_fips="63000",
        place_name="Seattle city",
        cbsa_code="42660",
        cbsa_name="Seattle-Tacoma-Bellevue, WA",
    )

    acs_row = [
        "Seattle city, Washington",
        "1000",
        "600",
        "100",
        "150",
        "70",
        "5",
        "5",
        "10",
        "60",
    ]
    acs = parse_acs_demographics_row(acs_row, "place", "Seattle city, Washington")
    assert acs is not None
    assert acs["white_percentage"] == 60.0
    assert acs["asian_percentage"] == 15.0
    assert acs["geographic_scope"] == "place"
    assert "dhh_community" not in acs


def test_parse_acs_dhh_row():
    # 10 B03002 columns + 19 B18102 columns
    b03002 = [
        "Seattle city, Washington",
        "10000",
        "6000",
        "1000",
        "1500",
        "700",
        "50",
        "50",
        "100",
        "600",
    ]
    b18102 = [
        "10000",  # B18102_001E total civilian noninstitutionalized
        # Male DHH: <5, 5-17, 18-34, 35-64, 65-74, 75+
        "5",
        "15",
        "40",
        "80",
        "60",
        "100",
        # Female DHH: <5, 5-17, 18-34, 35-64, 65-74, 75+
        "5",
        "10",
        "35",
        "60",
        "40",
        "150",
        # 18-34 total (Male, Female) -> 3000
        "1500",
        "1500",
        # 65+ total (Male 65-74, 75+, Female 65-74, 75+) -> 2000 (so under 65 = 8000)
        "500",
        "400",
        "600",
        "500",
    ]
    row = [*b03002, *b18102]
    dhh = parse_acs_dhh_row(row, "place", "Seattle city, Washington")
    assert dhh is not None
    assert dhh["total_population"] == 10000
    assert dhh["dhh_count"] == 600
    assert dhh["dhh_percentage"] == 6.0
    assert dhh["young_adult_dhh_count"] == 75
    assert dhh["young_adult_population"] == 3000
    assert dhh["young_adult_dhh_percentage"] == 2.5
    assert dhh["under_65_dhh_count"] == 250
    assert dhh["under_65_population"] == 8000
    assert dhh["under_65_dhh_percentage"] == 3.12

    combined = parse_acs_demographics_row(row, "place", "Seattle city, Washington")
    assert combined is not None
    assert combined["dhh_community"] == dhh
