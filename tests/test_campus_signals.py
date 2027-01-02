import sys
from pathlib import Path

import pytest

from scripts import sidewalk_maps, terrain, walkability, web_accessibility


def test_terrain_grid_and_metrics():
    pts = terrain.sample_grid(47.6553, -122.3035, radius_m=500)
    assert len(pts) == 9

    flat = terrain.compute_terrain_metrics([10.0] * 9, radius_m=500)
    assert flat is not None
    assert flat["hilliness_label"] == "Mostly flat"
    assert flat["avg_grade_percent"] == 0.0
    assert flat["elevation_relief_m"] == 0.0

    # 30 m step per 500 m horizontally -> 6.0% grade
    sloped = terrain.compute_terrain_metrics(
        [10.0, 40.0, 70.0, 10.0, 40.0, 70.0, 10.0, 40.0, 70.0], radius_m=500
    )
    assert sloped is not None
    assert sloped["elevation_relief_m"] == 60.0
    assert sloped["max_grade_percent"] == 6.0
    assert sloped["hilliness_label"] == "Moderately hilly"


def test_walkability_walkscore_and_alltransit(tmp_path: Path):
    ws = walkability.parse_walkscore_response(
        {
            "status": 1,
            "walkscore": 88,
            "description": "Very Walkable",
            "transit": {"score": 72, "description": "Excellent Transit"},
            "bike": {"score": 81, "description": "Very Bikeable"},
        }
    )
    assert ws is not None
    assert ws["walk_score"] == 88
    assert ws["transit_score"] == 72
    assert ws["bike_score"] == 81

    csv_path = tmp_path / "alltransit.csv"
    csv_path.write_text(
        "geoid,alltransit_performance_score\n"
        "5363000,8.4\n"
        "53033,6.2\n",
        encoding="utf-8",
    )
    by_fips = walkability.load_alltransit_csv(csv_path)
    rows, counts = walkability.match_alltransit(
        [
            {"slug": "uw", "county_fips": "53033", "place_fips": "63000"},
            {"slug": "rural", "county_fips": "53033", "place_fips": ""},
            {"slug": "none", "county_fips": "99999", "place_fips": ""},
        ],
        by_fips,
    )
    assert counts == {"matched": 2, "unmatched": 1}
    by_slug = {r["college_slug"]: r["data"] for r in rows}
    assert by_slug["uw"]["transit_score"] == 84
    assert by_slug["rural"]["transit_score"] == 62

    epa_path = tmp_path / "epa_sld.csv"
    epa_path.write_text(
        "GEOID20,NatWalkInd,D4A_Ranked\n"
        "530330001001,16.0,18\n"
        "530330002001,18.0,14\n",
        encoding="utf-8",
    )
    epa_map = walkability.load_epa_sld_csv(epa_path)
    epa_rows, epa_counts = walkability.match_epa_sld(
        [{"slug": "uw", "county_fips": "53033"}], epa_map
    )
    assert epa_counts == {"matched": 1}
    assert epa_rows[0]["data"]["walk_score"] == 85
    assert epa_rows[0]["data"]["walk_description"] == "Most Walkable"
    assert epa_rows[0]["data"]["transit_score"] == 80


def test_web_accessibility_url_extraction_and_audit_rows():
    urls = web_accessibility.extract_urls(
        {
            "university_summary": {"website_url": "www.washington.edu"},
            "accessibility_info": {"dso_url": "https://depts.washington.edu/uwdrs/"},
        }
    )
    assert urls == {
        "homepage_url": "https://www.washington.edu",
        "dso_url": "https://depts.washington.edu/uwdrs/",
    }

    rows = web_accessibility.build_audit_source_rows(
        [
            {
                "slug": "uw",
                "checked_at": "2027-01-01T12:00:00Z",
                "homepage": {
                    "url": "https://www.washington.edu",
                    "status": 200,
                    "ok": True,
                    "violations_total": 2,
                    "critical": 0,
                    "serious": 1,
                    "moderate": 1,
                    "minor": 0,
                    "top_issues": ["color-contrast", "image-alt"],
                },
                "dso": {
                    "url": "https://depts.washington.edu/uwdrs/",
                    "status": 404,
                    "ok": False,
                },
            }
        ]
    )
    assert len(rows) == 1
    assert rows[0]["data"]["homepage"]["violations_total"] == 2
    assert rows[0]["data"]["dso"]["ok"] is False


@pytest.mark.parametrize(
    "module,argv",
    [
        (terrain, ["terrain", "--apply"]),
        (walkability, ["walkability", "--apply"]),
        (web_accessibility, ["web_accessibility", "--links-only", "--apply"]),
        (sidewalk_maps, ["sidewalk_maps", "--apply"]),
    ],
)
def test_campus_signal_scripts_require_real_tables_confirmation(
    monkeypatch, module, argv
):
    monkeypatch.setenv("USE_TEST_TABLES", "false")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(
        module, "get_supabase", lambda: pytest.fail("connected to Supabase")
    )
    with pytest.raises(SystemExit):
        module.main()


def test_sidewalk_maps_polygon_and_bounds_matching():
    am_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "key": "wa.seattle",
                    "name": "Seattle, WA",
                    "bounds": [-122.45, 47.49, -122.22, 47.74],
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-122.45, 47.49],
                            [-122.22, 47.49],
                            [-122.22, 47.74],
                            [-122.45, 47.74],
                            [-122.45, 47.49],
                        ]
                    ],
                },
            }
        ],
    }
    ps_json = {
        "status": "OK",
        "cities": [
            {
                "city_id": "seattle-wa",
                "city_name_formatted": "Seattle, WA",
                "url": "https://sidewalk-sea.cs.washington.edu",
                "visibility": "public",
                "bounds": {
                    "west": -122.45,
                    "south": 47.49,
                    "east": -122.22,
                    "north": 47.74,
                },
            }
        ],
    }
    regions = sidewalk_maps.parse_accessmap_regions(am_geojson)
    cities = sidewalk_maps.parse_project_sidewalk_cities(ps_json)
    rows, counts = sidewalk_maps.match_colleges_sidewalk_maps(
        [
            {
                "slug": "uw-seattle",
                "city": "Seattle",
                "state": "WA",
                "lat": 47.6553,
                "lon": -122.3035,
            },
            {
                "slug": "remote-college",
                "city": "Pullman",
                "state": "WA",
                "lat": 46.7319,
                "lon": -117.1542,
            },
        ],
        regions,
        cities,
    )
    assert counts == {"accessmap": 1, "project_sidewalk": 1}
    assert len(rows) == 1
    assert rows[0]["college_slug"] == "uw-seattle"
    assert "region=wa.seattle" in rows[0]["data"]["accessmap"]["url"]
    assert (
        rows[0]["data"]["project_sidewalk"]["url"]
        == "https://sidewalk-sea.cs.washington.edu"
    )
