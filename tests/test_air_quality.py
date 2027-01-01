import io
import sys
import zipfile

import pytest

from scripts import air_quality

COUNTY_CSV = (
    "State,County,Year,Days with AQI,Good Days,Moderate Days,"
    "Unhealthy for Sensitive Groups Days,Unhealthy Days,"
    "Very Unhealthy Days,Hazardous Days,Max AQI,90th Percentile AQI,"
    "Median AQI,Days CO,Days NO2,Days Ozone,Days PM2.5,Days PM10\n"
    "Washington,King,2025,365,310,48,5,2,0,0,162,64,34,0,12,95,250,8\n"
    "Missouri,Saint Louis,2025,360,250,95,12,3,0,0,175,78,44,0,5,200,150,5\n"
)

CBSA_CSV = (
    "CBSA,CBSA Code,Year,Days with AQI,Good Days,Moderate Days,"
    "Unhealthy for Sensitive Groups Days,Unhealthy Days,"
    "Very Unhealthy Days,Hazardous Days,Max AQI,90th Percentile AQI,"
    "Median AQI,Days CO,Days NO2,Days Ozone,Days PM2.5,Days PM10\n"
    '"Seattle-Tacoma-Bellevue, WA",42660,2025,365,305,52,6,2,0,0,165,66,36,0,10,90,260,5\n'
)


def _zip_bytes(filename: str, content: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(filename, content)
    return buf.getvalue()


def test_normalize_county_name():
    assert air_quality.normalize_county_name("King County") == "king"
    assert air_quality.normalize_county_name("St. Louis County") == "st louis"
    assert air_quality.normalize_county_name("Saint Louis") == "st louis"
    assert air_quality.normalize_county_name("Orleans Parish") == "orleans"
    assert air_quality.normalize_county_name("Anchorage Municipality") == "anchorage"


def test_load_county_and_cbsa_from_zip_and_csv():
    county_map = air_quality.load_county_aqi(
        _zip_bytes("annual_aqi_by_county_2025.csv", COUNTY_CSV)
    )
    king = county_map[("washington", "king")]
    assert king["year"] == 2025
    assert king["median_aqi"] == 34
    assert king["percentile_90_aqi"] == 64
    assert king["max_aqi"] == 162
    assert king["unhealthy_total_days"] == 7
    assert king["primary_pollutant"] == "PM2.5"
    assert king["geographic_scope"] == "county"

    cbsa_map = air_quality.load_cbsa_aqi(CBSA_CSV.encode("utf-8"))
    seattle_cbsa = cbsa_map["42660"]
    assert seattle_cbsa["geographic_scope"] == "cbsa"
    assert seattle_cbsa["median_aqi"] == 36
    assert seattle_cbsa["unhealthy_total_days"] == 8


def test_match_colleges_uses_county_then_cbsa_fallback():
    county_map = air_quality.load_county_aqi(COUNTY_CSV.encode("utf-8"))
    cbsa_map = air_quality.load_cbsa_aqi(CBSA_CSV.encode("utf-8"))
    fips_names = {
        "53033": ("washington", "king"),
        "53053": ("washington", "pierce"),  # not in county_map -> falls back to CBSA
    }
    colleges = [
        {"slug": "uw", "county_fips": "53033", "cbsa_code": "42660"},
        {"slug": "plu", "county_fips": "53053", "cbsa_code": "42660"},
        {"slug": "remote", "county_fips": "99999", "cbsa_code": ""},
    ]
    rows, counts = air_quality.match_colleges_aqi(
        colleges, county_map, fips_names, cbsa_map
    )
    assert counts == {"county": 1, "cbsa": 1, "unmatched": 1}
    by_slug = {r["college_slug"]: r["data"] for r in rows}
    assert by_slug["uw"]["geographic_scope"] == "county"
    assert by_slug["plu"]["geographic_scope"] == "cbsa"
    assert "remote" not in by_slug


def test_real_tables_requires_confirmation(monkeypatch):
    monkeypatch.setenv("USE_TEST_TABLES", "false")
    monkeypatch.setattr(sys, "argv", ["air_quality", "--year", "2025", "--apply"])
    monkeypatch.setattr(
        air_quality, "get_supabase", lambda: pytest.fail("connected to Supabase")
    )
    with pytest.raises(SystemExit):
        air_quality.main()
