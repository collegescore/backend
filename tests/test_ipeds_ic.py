from scripts.ipeds_ic import parse_ipeds_ic_row


def test_parse_ipeds_ic_more_than_3_percent():
    parsed = parse_ipeds_ic_row(
        {
            "UNITID": "236948",
            "DISAB": "2",
            "DISABPCT": "11.4",
            "ROOM": "1",
            "DISTCRS": "1",
            "DISTPGS": "1",
            "DISTNCED": "2",
            "STUSRV1": "2",
            "STUSRV2": "1",
            "STUSRV8": "1",
        },
        year=2023,
    )
    assert parsed == (
        236948,
        {
            "year": 2023,
            "disabled_undergrad_indicator": "more_than_3",
            "disabled_undergrad_pct": 11.4,
            "disabled_undergrad_label": "11.4%",
            "offers_on_campus_housing": True,
            "offers_distance_courses": True,
            "offers_distance_programs": True,
            "exclusively_distance": False,
            "offers_remedial_services": False,
            "offers_academic_counseling": True,
            "offers_on_campus_daycare": True,
        },
    )


def test_parse_ipeds_ic_3_percent_or_less():
    parsed = parse_ipeds_ic_row(
        {
            "UNITID": "100654",
            "DISAB": "1",
            "DISABPCT": ".",
            "ROOM": "1",
        },
        year=2023,
    )
    assert parsed == (
        100654,
        {
            "year": 2023,
            "disabled_undergrad_indicator": "3_or_less",
            "disabled_undergrad_label": "3% or less",
            "offers_on_campus_housing": True,
        },
    )


def test_parse_ipeds_ic_ignores_empty_row():
    assert parse_ipeds_ic_row({"UNITID": "123456", "DISAB": "-2"}, year=2023) is None
    assert parse_ipeds_ic_row({"UNITID": ""}, year=2023) is None
