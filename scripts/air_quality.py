"""Load EPA AirData annual AQI summaries into college_air_quality.

Reads EPA's pre-generated annual AQI CSV or ZIP files (county-level, with optional
CBSA metro fallback for counties without a local monitor) and matches them to
colleges using `county_fips` and `cbsa_code`.

Safe by default: previews matches unless `--apply` is passed, and refuses to write
to the real `colleges` tables unless `--real-tables` is passed too.

Examples:
    python -m scripts.air_quality --year 2025
    python -m scripts.air_quality --county-file annual_aqi_by_county_2025.zip --cbsa-file annual_aqi_by_cbsa_2025.zip
    USE_TEST_TABLES=false python -m scripts.air_quality --year 2025 --apply --real-tables
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import merge_sources, save_source  # noqa: E402
from scripts.crosswalk.enrich_colleges import load_colleges  # noqa: E402
from scripts.crosswalk.sources import CENSUS_ACS5_URL, _get_json  # noqa: E402

EPA_AIRDATA_PAGE = "https://aqs.epa.gov/aqsweb/airdata/download_files.html"
EPA_COUNTY_ZIP_URL = (
    "https://aqs.epa.gov/aqsweb/airdata/annual_aqi_by_county_{year}.zip"
)
EPA_CBSA_ZIP_URL = "https://aqs.epa.gov/aqsweb/airdata/annual_aqi_by_cbsa_{year}.zip"

_COUNTY_SUFFIX_RE = re.compile(
    r"\s+(county|parish|borough|census area|municipality|city and borough|municipio|city)$",
    re.IGNORECASE,
)

_POLLUTANT_COLUMNS = [
    ("Days PM2.5", "PM2.5"),
    ("Days Ozone", "Ozone"),
    ("Days PM10", "PM10"),
    ("Days NO2", "NO2"),
    ("Days CO", "CO"),
]


def normalize_county_name(name: str) -> str:
    """Normalize a county/parish/borough name for matching Census to EPA rows."""
    cleaned = name.strip().lower()
    cleaned = cleaned.replace("saint ", "st ").replace("st. ", "st ")
    cleaned = _COUNTY_SUFFIX_RE.sub("", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned).strip()
    return cleaned


def normalize_state_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.strip().lower()).strip()


def _parse_int(raw: Optional[str]) -> int:
    if raw is None or raw == "":
        return 0
    try:
        return int(float(raw.strip()))
    except ValueError:
        return 0


def _primary_pollutant(row: Dict[str, str]) -> Optional[str]:
    best_label: Optional[str] = None
    best_days = 0
    for col, label in _POLLUTANT_COLUMNS:
        days = _parse_int(row.get(col))
        if days > best_days:
            best_days = days
            best_label = label
    return best_label


def parse_epa_aqi_row(
    row: Dict[str, str], geographic_scope: str, geographic_name: str
) -> Optional[Dict[str, Any]]:
    """Parse one EPA annual AQI CSV row into a CollegeScore air_quality payload."""
    days_with_aqi = _parse_int(row.get("Days with AQI"))
    if days_with_aqi <= 0:
        return None

    good = _parse_int(row.get("Good Days"))
    moderate = _parse_int(row.get("Moderate Days"))
    usg = _parse_int(row.get("Unhealthy for Sensitive Groups Days"))
    unhealthy = _parse_int(row.get("Unhealthy Days"))
    very_unhealthy = _parse_int(row.get("Very Unhealthy Days"))
    hazardous = _parse_int(row.get("Hazardous Days"))
    unhealthy_total = usg + unhealthy + very_unhealthy + hazardous

    payload: Dict[str, Any] = {
        "year": _parse_int(row.get("Year")),
        "days_with_aqi": days_with_aqi,
        "good_days": good,
        "moderate_days": moderate,
        "unhealthy_for_sensitive_groups_days": usg,
        "unhealthy_days": unhealthy,
        "very_unhealthy_days": very_unhealthy,
        "hazardous_days": hazardous,
        "unhealthy_total_days": unhealthy_total,
        "median_aqi": _parse_int(row.get("Median AQI")),
        "percentile_90_aqi": _parse_int(row.get("90th Percentile AQI")),
        "max_aqi": _parse_int(row.get("Max AQI")),
        "geographic_scope": geographic_scope,
        "geographic_name": geographic_name,
        "source": "U.S. Environmental Protection Agency (AirData Annual AQI Summary)",
    }
    primary = _primary_pollutant(row)
    if primary:
        payload["primary_pollutant"] = primary
    return payload


def _read_csv_rows(path_or_bytes: Path | bytes) -> List[Dict[str, str]]:
    """Read rows from a CSV file, a ZIP containing a CSV, or raw ZIP/CSV bytes."""
    if isinstance(path_or_bytes, Path):
        raw = path_or_bytes.read_bytes()
    else:
        raw = path_or_bytes

    if zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                raise ValueError("ZIP archive contains no CSV file")
            text = zf.read(csv_names[0]).decode("utf-8-sig")
    else:
        text = raw.decode("utf-8-sig")

    return list(csv.DictReader(io.StringIO(text)))


def load_county_aqi(
    path_or_bytes: Path | bytes,
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Return {(normalized_state, normalized_county): parsed_aqi} from EPA county CSV."""
    by_county: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in _read_csv_rows(path_or_bytes):
        state = (row.get("State") or "").strip()
        county = (row.get("County") or "").strip()
        if not state or not county:
            continue
        parsed = parse_epa_aqi_row(row, "county", f"{county}, {state}")
        if parsed:
            key = (normalize_state_name(state), normalize_county_name(county))
            by_county[key] = parsed
    return by_county


def load_cbsa_aqi(path_or_bytes: Path | bytes) -> Dict[str, Dict[str, Any]]:
    """Return {cbsa_code: parsed_aqi} from EPA CBSA CSV."""
    by_cbsa: Dict[str, Dict[str, Any]] = {}
    for row in _read_csv_rows(path_or_bytes):
        code = (row.get("CBSA Code") or "").strip()
        name = (row.get("CBSA") or "").strip()
        if not code:
            continue
        parsed = parse_epa_aqi_row(row, "cbsa", name or f"CBSA {code}")
        if parsed:
            by_cbsa[code] = parsed
    return by_cbsa


def fetch_census_county_names(
    api_key: Optional[str] = None,
) -> Dict[str, Tuple[str, str]]:
    """Fetch {county_fips: (normalized_state, normalized_county)} in one Census call."""
    params: Dict[str, str] = {"get": "NAME", "for": "county:*"}
    key = api_key or os.getenv("CENSUS_API_KEY")
    if key:
        params["key"] = key
    data = _get_json(CENSUS_ACS5_URL, params) or []
    mapping: Dict[str, Tuple[str, str]] = {}
    for row in data[1:]:
        if len(row) < 3:
            continue
        full_name, state_fips, county_code = row[0], row[1], row[2]
        parts = [p.strip() for p in full_name.rsplit(",", 1)]
        if len(parts) != 2:
            continue
        county_part, state_part = parts
        fips = f"{str(state_fips).zfill(2)}{str(county_code).zfill(3)}"
        mapping[fips] = (
            normalize_state_name(state_part),
            normalize_county_name(county_part),
        )
    return mapping


def _download_bytes(url: str, timeout: int = 60) -> bytes:
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"Failed to download {url}: HTTP {resp.status_code}")
    return resp.content


def match_colleges_aqi(
    colleges: Iterable[Dict[str, Any]],
    county_aqi: Dict[Tuple[str, str], Dict[str, Any]],
    county_fips_to_name: Dict[str, Tuple[str, str]],
    cbsa_aqi: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], Counter]:
    """Match colleges to county AQI, falling back to CBSA AQI if available."""
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    counts: Counter = Counter()

    for college in colleges:
        slug = college["slug"]
        county_fips = str(college.get("county_fips") or "").strip()
        cbsa_code = str(college.get("cbsa_code") or "").strip()

        matched: Optional[Dict[str, Any]] = None
        if county_fips and county_fips in county_fips_to_name:
            matched = county_aqi.get(county_fips_to_name[county_fips])
            if matched:
                counts["county"] += 1

        if matched is None and cbsa_code and cbsa_aqi:
            matched = cbsa_aqi.get(cbsa_code)
            if matched:
                counts["cbsa"] += 1

        if matched is None:
            counts["unmatched"] += 1
            continue

        rows.append(
            {
                "college_slug": slug,
                "data": matched,
                "source_url": EPA_AIRDATA_PAGE,
                "collected_at": collected_at,
            }
        )
    return rows, counts


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Load EPA AirData annual AQI summaries into college_air_quality."
    )
    parser.add_argument(
        "--year",
        type=int,
        help="EPA AirData calendar year to download (e.g. 2025).",
    )
    parser.add_argument(
        "--county-file",
        type=Path,
        help="Local annual_aqi_by_county_YYYY.csv or .zip file.",
    )
    parser.add_argument(
        "--cbsa-file",
        type=Path,
        help="Optional local annual_aqi_by_cbsa_YYYY.csv or .zip file for fallback.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview matches without writing to Supabase (default).",
    )
    mode.add_argument("--apply", action="store_true", help="Write to Supabase.")
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Allow --apply to write to the real colleges tables.",
    )
    args = parser.parse_args()

    if not args.county_file and not args.year:
        parser.error("Provide either --year or --county-file.")

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    county_source: Path | bytes = (
        args.county_file
        if args.county_file
        else _download_bytes(EPA_COUNTY_ZIP_URL.format(year=args.year))
    )
    cbsa_source: Optional[Path | bytes] = None
    if args.cbsa_file:
        cbsa_source = args.cbsa_file
    elif args.year:
        try:
            cbsa_source = _download_bytes(EPA_CBSA_ZIP_URL.format(year=args.year))
        except RuntimeError as exc:
            print(f"Warning: skipping CBSA fallback ({exc})", flush=True)

    county_aqi = load_county_aqi(county_source)
    cbsa_aqi = load_cbsa_aqi(cbsa_source) if cbsa_source is not None else {}
    county_names = fetch_census_county_names()

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    source_rows, counts = match_colleges_aqi(
        colleges, county_aqi, county_names, cbsa_aqi
    )
    print(
        f"Matched {len(source_rows)}/{len(colleges)} colleges "
        f"(county={counts['county']}, cbsa={counts['cbsa']}, "
        f"unmatched={counts['unmatched']})."
    )

    if args.apply and source_rows:
        save_source(supabase, "air_quality", source_rows)
        changed = merge_sources(supabase)
        print(f"Saved {len(source_rows)} air_quality rows; merged {changed} colleges.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
