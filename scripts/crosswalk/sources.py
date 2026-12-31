"""
External data fetchers for College Scorecard (IPEDS), US Census Geocoder,
and US Census ACS 5-year demographics.

Key improvements over revised-backend/integrations.py:
- Anchors on IPEDS UNITID + (lat, lon) instead of 2 hardcoded cities.
- Uses Census Geocoder to resolve state_fips, county_fips, place_fips, and
  CBSA (metro area) for ANY US college.
- Uses ACS 5-year estimates (acs/acs5) instead of acs1 so smaller college towns
  (< 65,000 population) are covered, with automatic county fallback for
  unincorporated campuses.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

import requests

SCORECARD_URL = "https://api.data.gov/ed/collegescorecard/v1/schools"
CENSUS_GEOCODER_URL = (
    "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
)
CENSUS_ACS5_URL = "https://api.census.gov/data/2023/acs/acs5"

_OWNERSHIP_MAP = {
    1: "Public",
    2: "Private nonprofit",
    3: "Private for-profit",
}

_PREDOMINANT_DEGREE_MAP = {
    1: "Certificate",
    2: "2-year",
    3: "4-year",
    4: "Graduate",
}


@dataclass(frozen=True)
class GeoIdentifiers:
    state_fips: str
    county_fips: str  # 5-digit state+county FIPS
    place_fips: Optional[str] = None  # 5-digit place code within state
    place_name: Optional[str] = None
    cbsa_code: Optional[str] = None  # 5-digit metro/micropolitan CBSA code
    cbsa_name: Optional[str] = None


def parse_scorecard_school(school: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a single College Scorecard API result into CollegeScore metadata."""
    school_meta = school.get("school", {})
    latest = school.get("latest", {})
    student = latest.get("student", {})
    demographics_raw = student.get("demographics", {})
    race = demographics_raw.get("race_ethnicity", {})
    completion = latest.get("completion", {})

    def pct(val: Any) -> Optional[float]:
        if val is None:
            return None
        return round(float(val) * 100, 2)

    student_demographics = {
        "white_percentage": pct(race.get("white")),
        "black_percentage": pct(race.get("black")),
        "hispanic_percentage": pct(race.get("hispanic")),
        "asian_percentage": pct(race.get("asian")),
        "american_indian_percentage": pct(race.get("aian")),
        "nhpi_percentage": pct(race.get("nhpi")),
        "multiracial_percentage": pct(race.get("two_or_more")),
        "other_percentage": pct(race.get("unknown")),
        "international_students_percentage": pct(race.get("non_resident_alien")),
        "first_generation_percentage": pct(demographics_raw.get("first_generation")),
        "completion_rate": pct(completion.get("consumer_rate")),
    }
    student_demographics = {
        k: v for k, v in student_demographics.items() if v is not None
    }

    website = school_meta.get("school_url")
    if website and not website.startswith(("http://", "https://")):
        website = f"https://{website}"

    pred_degree = school_meta.get("degrees_awarded", {}).get("predominant")
    ownership_code = school_meta.get("ownership")

    undergrad_size = student.get("size")
    grad_size = student.get("grad_students")
    enrollment_all = (student.get("enrollment") or {}).get("all")
    total_enrollment: Optional[int] = None
    if isinstance(enrollment_all, int):
        total_enrollment = enrollment_all
    elif isinstance(undergrad_size, int) and isinstance(grad_size, int):
        total_enrollment = undergrad_size + grad_size

    return {
        "ipeds_unitid": str(school["id"]) if school.get("id") is not None else None,
        "opeid": school.get("ope8_id") or school.get("ope6_id"),
        "name": school_meta.get("name"),
        "city": school_meta.get("city"),
        "state": school_meta.get("state"),
        "lat": school.get("location", {}).get("lat"),
        "lon": school.get("location", {}).get("lon"),
        "university_summary": {
            "website_url": website,
            "school_type": _PREDOMINANT_DEGREE_MAP.get(pred_degree),
            "school_ownership": _OWNERSHIP_MAP.get(ownership_code),
            "total_enrollment": total_enrollment,
            "undergrad_enrollment": undergrad_size,
            "student_demographics": student_demographics or None,
        },
    }


def fetch_scorecard_school(
    *,
    api_key: Optional[str] = None,
    ipeds_unitid: Optional[str] = None,
    name: Optional[str] = None,
    city: Optional[str] = None,
    state: Optional[str] = None,
    website_url: Optional[str] = None,
    timeout: int = 15,
) -> Optional[Dict[str, Any]]:
    """
    Fetch a school record from College Scorecard by UNITID (preferred) or
    validated name+state search. When searching by name, scores all candidates
    and returns None unless there is a single unambiguous high-confidence match.
    """
    key = api_key or os.getenv("SCORECARD_API_KEY")
    if not key:
        raise RuntimeError("SCORECARD_API_KEY is not set.")

    params: Dict[str, str] = {"api_key": key, "per_page": "10"}
    if ipeds_unitid:
        params["id"] = str(ipeds_unitid)
    elif name:
        params["school.name"] = name
        if state:
            params["school.state"] = state
    else:
        raise ValueError("Provide either ipeds_unitid or name.")

    resp = requests.get(SCORECARD_URL, params=params, timeout=timeout)
    resp.raise_for_status()
    results = resp.json().get("results", [])
    if not results:
        return None

    if ipeds_unitid:
        return parse_scorecard_school(results[0])

    # Score all returned candidates to avoid silently saving the wrong school
    from scripts.crosswalk.matcher import (
        CanonicalCollege,
        ExternalRecord,
        score_candidate,
    )

    target = ExternalRecord(
        external_id="target",
        name=name or "",
        city=city,
        state=state,
        website_url=website_url,
    )
    scored = []
    for raw in results:
        parsed = parse_scorecard_school(raw)
        cand = CanonicalCollege(
            ipeds_unitid=parsed.get("ipeds_unitid") or "",
            slug="",
            name=parsed.get("name") or "",
            city=parsed.get("city") or "",
            state=parsed.get("state") or "",
            opeid=parsed.get("opeid"),
            website_url=(parsed.get("university_summary") or {}).get("website_url"),
        )
        score, _method = score_candidate(cand, target)
        scored.append((score, parsed))

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_parsed = scored[0]
    is_ambiguous = len(scored) > 1 and (best_score - scored[1][0]) < 0.05
    if best_score < 0.90 or is_ambiguous:
        return None
    return best_parsed


def parse_census_geocoder_response(data: Dict[str, Any]) -> Optional[GeoIdentifiers]:
    """Extract state, county, place, and CBSA FIPS codes from Census Geocoder JSON."""
    geographies = data.get("result", {}).get("geographies", {})
    counties = geographies.get("Counties") or []
    if not counties:
        return None

    county = counties[0]
    state_fips = str(county.get("STATE", "")).zfill(2)
    county_code = str(county.get("COUNTY", "")).zfill(3)
    if not state_fips or not county_code:
        return None

    places = (
        geographies.get("Incorporated Places")
        or geographies.get("Census Designated Places")
        or []
    )
    place_fips = (
        str(places[0]["PLACE"]).zfill(5) if places and places[0].get("PLACE") else None
    )
    place_name = places[0].get("NAME") if places else None

    cbsas = (
        geographies.get("Core Based Statistical Areas")
        or geographies.get("Metropolitan Statistical Areas")
        or geographies.get("Micropolitan Statistical Areas")
        or []
    )
    cbsa_code = str(cbsas[0]["CBSA"]) if cbsas and cbsas[0].get("CBSA") else None
    cbsa_name = cbsas[0].get("NAME") if cbsas else None

    return GeoIdentifiers(
        state_fips=state_fips,
        county_fips=f"{state_fips}{county_code}",
        place_fips=place_fips,
        place_name=place_name,
        cbsa_code=cbsa_code,
        cbsa_name=cbsa_name,
    )


def geocode_coordinates(
    lat: float, lon: float, timeout: int = 15
) -> Optional[GeoIdentifiers]:
    """Resolve (lat, lon) to Census state/county/place/CBSA codes (no API key required)."""
    params: Dict[str, str] = {
        "x": str(lon),
        "y": str(lat),
        "benchmark": "Public_AR_Current",
        "vintage": "Current_Current",
        "layers": "all",
        "format": "json",
    }
    resp = requests.get(CENSUS_GEOCODER_URL, params=params, timeout=timeout)
    resp.raise_for_status()
    return parse_census_geocoder_response(resp.json())


def parse_acs_demographics_row(
    row: list[str], geographic_scope: str, geographic_name: str
) -> Optional[Dict[str, Any]]:
    """Parse an ACS B03002 row into race/ethnicity percentages."""
    if len(row) < 10:
        return None
    total_pop = int(row[1]) if row[1] else 0
    if total_pop <= 0:
        return None

    def pct(raw: str) -> float:
        return round((int(raw) / total_pop) * 100, 2) if raw else 0.0

    return {
        "white_percentage": pct(row[2]),
        "hispanic_percentage": pct(row[3]),
        "asian_percentage": pct(row[4]),
        "black_percentage": pct(row[5]),
        "nhpi_percentage": pct(row[6]),
        "american_indian_percentage": pct(row[7]),
        "other_percentage": pct(row[8]),
        "two_or_more_percentage": pct(row[9]),
        "geographic_scope": geographic_scope,
        "geographic_name": geographic_name,
        "source": "US Census Bureau (ACS 5-Year Estimates)",
    }


def fetch_census_demographics(
    geo: GeoIdentifiers, api_key: Optional[str] = None, timeout: int = 15
) -> Optional[Dict[str, Any]]:
    """
    Fetch ACS 5-year race/ethnicity demographics for a college's Census Place,
    automatically falling back to its County if the campus is unincorporated.
    """
    key = api_key or os.getenv("CENSUS_API_KEY")
    fields = (
        "NAME,B03002_001E,B03002_003E,B03002_012E,B03002_006E,"
        "B03002_004E,B03002_007E,B03002_005E,B03002_008E,B03002_009E"
    )

    attempts = []
    if geo.place_fips:
        attempts.append(("place", f"place:{geo.place_fips}", geo.place_name or ""))
    county_3 = geo.county_fips[-3:]
    attempts.append(("county", f"county:{county_3}", f"County FIPS {geo.county_fips}"))

    for scope, for_clause, fallback_name in attempts:
        params: Dict[str, Any] = {
            "get": fields,
            "for": for_clause,
            "in": f"state:{geo.state_fips}",
        }
        if key:
            params["key"] = key

        resp = requests.get(CENSUS_ACS5_URL, params=params, timeout=timeout)
        if resp.status_code != 200:
            continue
        data = resp.json()
        if len(data) > 1:
            row = data[1]
            parsed = parse_acs_demographics_row(row, scope, row[0] or fallback_name)
            if parsed:
                return parsed

    return None
