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
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional

import requests

SCORECARD_URL = "https://api.data.gov/ed/collegescorecard/v1/schools"
CENSUS_GEOCODER_URL = (
    "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
)
CENSUS_ACS5_URL = "https://api.census.gov/data/2023/acs/acs5"

# College Scorecard returns at most 100 schools per request
SCORECARD_BATCH_SIZE = 100

# Only request what parse_scorecard_school() reads; full records are very large
_SCORECARD_FIELDS = ",".join(
    [
        "id",
        "ope8_id",
        "ope6_id",
        "location.lat",
        "location.lon",
        "school.name",
        "school.city",
        "school.state",
        "school.school_url",
        "school.ownership",
        "school.degrees_awarded.predominant",
        "latest.student.size",
        "latest.student.grad_students",
        "latest.student.enrollment.all",
        "latest.student.demographics.race_ethnicity",
        "latest.student.demographics.first_generation",
        "latest.completion.consumer_rate",
    ]
)

_ACS_DIVERSITY_FIELDS = [
    "NAME",
    "B03002_001E",
    "B03002_003E",
    "B03002_012E",
    "B03002_006E",
    "B03002_004E",
    "B03002_007E",
    "B03002_005E",
    "B03002_008E",
    "B03002_009E",
]

# ACS Table B18102: Sex by Age by Hearing Difficulty (civilian noninstitutionalized)
_ACS_DHH_FIELDS = [
    "B18102_001E",  # Total population
    # Male with hearing difficulty: <5, 5-17, 18-34, 35-64, 65-74, 75+
    "B18102_004E",
    "B18102_007E",
    "B18102_010E",
    "B18102_013E",
    "B18102_016E",
    "B18102_019E",
    # Female with hearing difficulty: <5, 5-17, 18-34, 35-64, 65-74, 75+
    "B18102_023E",
    "B18102_026E",
    "B18102_029E",
    "B18102_032E",
    "B18102_035E",
    "B18102_038E",
    # 18-34 cohort totals (Male, Female)
    "B18102_009E",
    "B18102_028E",
    # 65+ cohort totals (Male 65-74, Male 75+, Female 65-74, Female 75+)
    "B18102_015E",
    "B18102_018E",
    "B18102_034E",
    "B18102_037E",
]

_ACS_FIELDS = ",".join([*_ACS_DIVERSITY_FIELDS, *_ACS_DHH_FIELDS])

_RETRY_STATUSES = {429, 500, 502, 503, 504}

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


def _get_json(
    url: str,
    params: Dict[str, str],
    timeout: int = 30,
    attempts: int = 3,
    missing_ok: bool = False,
) -> Any:
    """
    GET a JSON document, retrying temporary failures.

    Errors name only the host and the kind of failure. The exceptions raised by
    `requests` include the full URL, which would put API keys in the output.
    With `missing_ok`, "no data" responses (204/404) return None.
    """
    host = url.split("/")[2]
    problem = "no response"
    for attempt in range(attempts):
        if attempt:
            time.sleep(2**attempt)
        try:
            resp = requests.get(url, params=params, timeout=timeout)
        except requests.RequestException as exc:
            problem = type(exc).__name__
            continue
        if missing_ok and resp.status_code in (204, 404):
            return None
        if resp.status_code == 200:
            try:
                return resp.json()
            except ValueError:
                raise RuntimeError(f"{host} did not return JSON") from None
        problem = f"HTTP {resp.status_code}"
        if resp.status_code not in _RETRY_STATUSES:
            break
    raise RuntimeError(f"{host} request failed: {problem}")


def _scorecard_key(api_key: Optional[str] = None) -> str:
    key = api_key or os.getenv("SCORECARD_API_KEY")
    if not key:
        raise RuntimeError("SCORECARD_API_KEY is not set.")
    return key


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


def fetch_scorecard_schools_by_id(
    unitids: Iterable[str], api_key: Optional[str] = None
) -> Dict[str, Dict[str, Any]]:
    """Fetch many schools by UNITID, returning {unitid: parsed school}."""
    key = _scorecard_key(api_key)
    ids = list(dict.fromkeys(str(u) for u in unitids))
    schools: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(ids), SCORECARD_BATCH_SIZE):
        data = _get_json(
            SCORECARD_URL,
            {
                "api_key": key,
                "id": ",".join(ids[start : start + SCORECARD_BATCH_SIZE]),
                "per_page": str(SCORECARD_BATCH_SIZE),
                "fields": _SCORECARD_FIELDS,
                "keys_nested": "true",
            },
        )
        for raw in data.get("results", []):
            parsed = parse_scorecard_school(raw)
            schools[parsed["ipeds_unitid"]] = parsed
    return schools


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
    params: Dict[str, str] = {"api_key": _scorecard_key(api_key), "per_page": "10"}
    if ipeds_unitid:
        params["id"] = str(ipeds_unitid)
    elif name:
        params["school.name"] = name
        if state:
            params["school.state"] = state
    else:
        raise ValueError("Provide either ipeds_unitid or name.")

    results = _get_json(SCORECARD_URL, params, timeout=timeout).get("results", [])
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
    return parse_census_geocoder_response(
        _get_json(CENSUS_GEOCODER_URL, params, timeout=timeout)
    )


def _safe_nonneg_int(raw: Optional[str]) -> Optional[int]:
    """Parse a non-negative integer from a Census cell, rejecting null/sentinel values."""
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def parse_acs_dhh_row(
    row: list[str], geographic_scope: str, geographic_name: str
) -> Optional[Dict[str, Any]]:
    """Parse the B18102 hearing-difficulty slice of an ACS 5-year row."""
    offset = len(_ACS_DIVERSITY_FIELDS)
    if len(row) < offset + len(_ACS_DHH_FIELDS):
        return None

    vals = [_safe_nonneg_int(row[offset + i]) for i in range(len(_ACS_DHH_FIELDS))]
    total_pop = vals[0]
    if total_pop is None or total_pop <= 0:
        return None

    # All 12 "with hearing difficulty" cells must be present to compute a valid total
    male_dhh = vals[1:7]  # <5, 5-17, 18-34, 35-64, 65-74, 75+
    female_dhh = vals[7:13]  # <5, 5-17, 18-34, 35-64, 65-74, 75+
    if any(v is None for v in [*male_dhh, *female_dhh]):
        return None

    dhh_all = sum(v for v in [*male_dhh, *female_dhh] if v is not None)
    dhh_under_65 = sum(v for v in [*male_dhh[:4], *female_dhh[:4]] if v is not None)
    dhh_18_34 = (male_dhh[2] or 0) + (female_dhh[2] or 0)

    result: Dict[str, Any] = {
        "total_population": total_pop,
        "dhh_count": dhh_all,
        "dhh_percentage": round((dhh_all / total_pop) * 100, 2),
        "under_65_dhh_count": dhh_under_65,
        "young_adult_dhh_count": dhh_18_34,
        "geographic_scope": geographic_scope,
        "geographic_name": geographic_name,
        "source": "US Census Bureau (ACS 5-Year Estimates, Table B18102)",
    }

    male_18_34, female_18_34 = vals[13], vals[14]
    if male_18_34 is not None and female_18_34 is not None:
        pop_18_34 = male_18_34 + female_18_34
        if pop_18_34 > 0:
            result["young_adult_population"] = pop_18_34
            result["young_adult_dhh_percentage"] = round(
                (dhh_18_34 / pop_18_34) * 100, 2
            )

    pop_65_plus_parts = vals[15:19]
    if all(v is not None for v in pop_65_plus_parts):
        pop_under_65 = total_pop - sum(v for v in pop_65_plus_parts if v is not None)
        if pop_under_65 > 0:
            result["under_65_population"] = pop_under_65
            result["under_65_dhh_percentage"] = round(
                (dhh_under_65 / pop_under_65) * 100, 2
            )

    return result


def parse_acs_demographics_row(
    row: list[str], geographic_scope: str, geographic_name: str
) -> Optional[Dict[str, Any]]:
    """Parse an ACS B03002 (+ optional B18102) row into city demographics."""
    if len(row) < 10:
        return None
    total_pop = _safe_nonneg_int(row[1]) or 0
    if total_pop <= 0:
        return None

    def pct(raw: str) -> float:
        val = _safe_nonneg_int(raw)
        return round((val / total_pop) * 100, 2) if val is not None else 0.0

    parsed: Dict[str, Any] = {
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
    dhh = parse_acs_dhh_row(row, geographic_scope, geographic_name)
    if dhh:
        parsed["dhh_community"] = dhh
    return parsed


class CensusDemographics:
    """
    ACS 5-year race/ethnicity demographics by Census place or county.

    Downloads each state's places and counties once and reuses them, so enriching
    thousands of colleges takes about two requests per state. Safe to share
    between threads.
    """

    def __init__(self, api_key: Optional[str] = None):
        self._key = api_key or os.getenv("CENSUS_API_KEY")
        self._tables: Dict[tuple[str, str], Dict[str, list[str]]] = {}
        self._lock = threading.Lock()

    def _table(self, state_fips: str, scope: str) -> Dict[str, list[str]]:
        with self._lock:
            cached = self._tables.get((state_fips, scope))
            if cached is not None:
                return cached
            params = {
                "get": _ACS_FIELDS,
                "for": f"{scope}:*",
                "in": f"state:{state_fips}",
            }
            if self._key:
                params["key"] = self._key
            # Territories other than Puerto Rico have no ACS data
            data = _get_json(CENSUS_ACS5_URL, params, missing_ok=True) or []
            # The last column of each row is the place or county code
            table = {row[-1]: row for row in data[1:]}
            self._tables[(state_fips, scope)] = table
            return table

    def lookup(self, geo: GeoIdentifiers) -> Optional[Dict[str, Any]]:
        """Return place demographics, or the county's if there are none.

        If a place has diversity data but no B18102 DHH data, falls back to the
        county's B18102 row for `dhh_community`.
        """
        areas = [("county", geo.county_fips[-3:])]
        if geo.place_fips:
            areas.insert(0, ("place", geo.place_fips))
        for scope, code in areas:
            row = self._table(geo.state_fips, scope).get(code)
            if row:
                parsed = parse_acs_demographics_row(row, scope, row[0])
                if parsed:
                    if "dhh_community" not in parsed and scope == "place":
                        county_row = self._table(geo.state_fips, "county").get(
                            geo.county_fips[-3:]
                        )
                        if county_row:
                            county_dhh = parse_acs_dhh_row(
                                county_row, "county", county_row[0]
                            )
                            if county_dhh:
                                parsed["dhh_community"] = county_dhh
                    return parsed
        return None
