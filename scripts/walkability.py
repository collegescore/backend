"""Load walkability and transit scores into `college_walkability`.

Supports two modes:
1. Walk Score API (requires WALKSCORE_API_KEY env var) — fetches Walk Score,
   Transit Score, and Bike Score for each college's coordinates.
2. CNT AllTransit CSV (`--alltransit-file`) — open-data fallback matched by
   `place_fips` or `county_fips` (no API key required).

Safe by default: previews without writing unless `--apply` is passed, and refuses
to write to the real tables unless `--real-tables` is passed too.

Examples:
    python -m scripts.walkability --limit 10
    python -m scripts.walkability --alltransit-file alltransit_places.csv
    USE_TEST_TABLES=false python -m scripts.walkability --all --apply --real-tables
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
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
from scripts.crosswalk.enrich_colleges import (  # noqa: E402
    find_scorecard_schools,
    load_colleges,
)
from scripts.crosswalk.sources import SCORECARD_BATCH_SIZE, _get_json  # noqa: E402

WALKSCORE_API_URL = "https://api.walkscore.com/score"
WALKSCORE_SOURCE_URL = "https://www.walkscore.com/"
ALLTRANSIT_SOURCE_URL = "https://alltransit.cnt.org/"
EPA_NWI_SOURCE_URL = "https://www.epa.gov/smartgrowth/smart-location-mapping"
EPA_SLD_CSV_URL = (
    "https://edg.epa.gov/data/public/OA/EPA_SmartLocationDatabase_V3_Jan_2021_Final.csv"
)


def parse_walkscore_response(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize a Walk Score JSON response into a CollegeScore walkability payload."""
    if not isinstance(data, dict) or data.get("status") != 1:
        return None
    result: Dict[str, Any] = {"source": "Walk Score"}
    if isinstance(data.get("walkscore"), (int, float)):
        result["walk_score"] = int(round(float(data["walkscore"])))
    if data.get("description"):
        result["walk_description"] = str(data["description"])

    transit = data.get("transit")
    if isinstance(transit, dict) and isinstance(transit.get("score"), (int, float)):
        result["transit_score"] = int(round(float(transit["score"])))
        if transit.get("description"):
            result["transit_description"] = str(transit["description"])

    bike = data.get("bike")
    if isinstance(bike, dict) and isinstance(bike.get("score"), (int, float)):
        result["bike_score"] = int(round(float(bike["score"])))
        if bike.get("description"):
            result["bike_description"] = str(bike["description"])

    if "walk_score" not in result and "transit_score" not in result:
        return None
    return result


def fetch_walkscore(
    lat: float,
    lon: float,
    address: str,
    api_key: Optional[str] = None,
    timeout: int = 15,
) -> Optional[Dict[str, Any]]:
    key = api_key or os.getenv("WALKSCORE_API_KEY")
    if not key:
        raise RuntimeError("WALKSCORE_API_KEY is not set.")
    data = _get_json(
        WALKSCORE_API_URL,
        {
            "format": "json",
            "address": address,
            "lat": str(lat),
            "lon": str(lon),
            "transit": "1",
            "bike": "1",
            "wsapikey": key,
        },
        timeout=timeout,
        missing_ok=True,
    )
    return parse_walkscore_response(data) if isinstance(data, dict) else None


def _alltransit_label(score_10: float) -> str:
    if score_10 >= 8.0:
        return "Very High Transit Connectivity"
    if score_10 >= 6.0:
        return "High Transit Connectivity"
    if score_10 >= 4.0:
        return "Moderate Transit Connectivity"
    return "Low Transit Connectivity"


def load_alltransit_csv(path: Path) -> Dict[str, Dict[str, Any]]:
    """Load CNT AllTransit CSV keyed by 5-digit county FIPS or 7-digit state+place FIPS."""
    by_fips: Dict[str, Dict[str, Any]] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            fips = (
                row.get("geoid")
                or row.get("GEOID")
                or row.get("fips")
                or row.get("FIPS")
                or ""
            ).strip()
            raw_score = (
                row.get("alltransit_performance_score")
                or row.get("performance_score")
                or row.get("score")
                or ""
            ).strip()
            if not fips or not raw_score:
                continue
            try:
                score_10 = float(raw_score)
            except ValueError:
                continue
            # Scale AllTransit 0-10 score to 0-100 for display parity
            by_fips[fips] = {
                "transit_score": int(round(min(max(score_10 * 10.0, 0.0), 100.0))),
                "transit_description": _alltransit_label(score_10),
                "alltransit_score": round(score_10, 1),
                "source": "Center for Neighborhood Technology (AllTransit)",
            }
    return by_fips


def match_alltransit(
    colleges: Iterable[Dict[str, Any]], by_fips: Dict[str, Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], Counter[str]]:
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for college in colleges:
        slug = college["slug"]
        county_fips = str(college.get("county_fips") or "").strip()
        place_fips = str(college.get("place_fips") or "").strip()
        place_geoid = (
            f"{county_fips[:2]}{place_fips.zfill(5)}"
            if len(county_fips) == 5 and place_fips
            else ""
        )
        matched = (by_fips.get(place_geoid) if place_geoid else None) or by_fips.get(
            county_fips
        )
        if not matched:
            counts["unmatched"] += 1
            continue
        counts["matched"] += 1
        rows.append(
            {
                "college_slug": slug,
                "data": matched,
                "source_url": ALLTRANSIT_SOURCE_URL,
                "collected_at": collected_at,
            }
        )
    return rows, counts


def _epa_walk_label(nwi: float) -> str:
    if nwi >= 15.26:
        return "Most Walkable"
    if nwi >= 10.51:
        return "Above Average Walkability"
    if nwi >= 5.76:
        return "Below Average Walkability"
    return "Least Walkable"


def load_epa_sld_csv(path: Path) -> Dict[str, Dict[str, Any]]:
    """Aggregate EPA Smart Location Database CSV by 5-digit county FIPS (free, no key)."""
    sums: Dict[str, List[float]] = {}
    transit_sums: Dict[str, List[float]] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            geoid = (row.get("GEOID20") or row.get("GEOID10") or "").strip()
            if len(geoid) < 5 or not geoid[:5].isdigit():
                continue
            county_fips = geoid[:5]
            raw_walk = (row.get("NatWalkInd") or "").strip()
            if raw_walk:
                try:
                    val = float(raw_walk)
                    sums.setdefault(county_fips, []).append(val)
                except ValueError:
                    pass
            raw_transit = (row.get("D4A_Ranked") or "").strip()
            if raw_transit:
                try:
                    tval = float(raw_transit)
                    if tval > 0:
                        transit_sums.setdefault(county_fips, []).append(tval)
                except ValueError:
                    pass

    by_county: Dict[str, Dict[str, Any]] = {}
    for county_fips, vals in sums.items():
        avg_nwi = sum(vals) / len(vals)
        entry: Dict[str, Any] = {
            "walk_score": int(round(min(max((avg_nwi / 20.0) * 100.0, 0.0), 100.0))),
            "walk_description": _epa_walk_label(avg_nwi),
            "epa_walkability_index": round(avg_nwi, 1),
            "source": "U.S. EPA National Walkability Index",
        }
        tvals = transit_sums.get(county_fips)
        if tvals:
            avg_t = sum(tvals) / len(tvals)
            entry["transit_score"] = int(
                round(min(max((avg_t / 20.0) * 100.0, 0.0), 100.0))
            )
            entry["transit_description"] = (
                "High Transit Proximity"
                if avg_t >= 15.0
                else (
                    "Moderate Transit Proximity"
                    if avg_t >= 10.0
                    else "Limited Transit Proximity"
                )
            )
        by_county[county_fips] = entry
    return by_county


def match_epa_sld(
    colleges: Iterable[Dict[str, Any]], by_county: Dict[str, Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], Counter[str]]:
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for college in colleges:
        county_fips = str(college.get("county_fips") or "").strip()
        matched = by_county.get(county_fips) if county_fips else None
        if not matched:
            counts["unmatched"] += 1
            continue
        counts["matched"] += 1
        rows.append(
            {
                "college_slug": college["slug"],
                "data": matched,
                "source_url": EPA_NWI_SOURCE_URL,
                "collected_at": collected_at,
            }
        )
    return rows, counts


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Load walkability/transit scores into college_walkability."
    )
    parser.add_argument(
        "--alltransit-file",
        type=Path,
        help="Load CNT AllTransit CSV instead of calling the Walk Score API.",
    )
    parser.add_argument(
        "--epa-sld-file",
        type=Path,
        help="Load U.S. EPA Smart Location Database CSV (free, no API key).",
    )
    parser.add_argument(
        "--download-epa",
        action="store_true",
        help="Download the U.S. EPA Smart Location Database CSV automatically.",
    )
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--limit", type=int, default=10)
    amount.add_argument("--all", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--real-tables", action="store_true")
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    if not args.all:
        colleges = colleges[: args.limit]

    if args.download_epa or args.epa_sld_file:
        epa_path = args.epa_sld_file
        if args.download_epa:
            print(
                f"Downloading EPA Smart Location Database from {EPA_SLD_CSV_URL}...",
                flush=True,
            )
            resp = requests.get(EPA_SLD_CSV_URL, timeout=180, stream=True)
            if resp.status_code != 200:
                raise RuntimeError(f"EPA SLD download failed: HTTP {resp.status_code}")
            tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False)
            with tmp as handle:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        handle.write(chunk)
            epa_path = Path(tmp.name)
        assert epa_path is not None
        by_county = load_epa_sld_csv(epa_path)
        source_rows, counts = match_epa_sld(colleges, by_county)
        print(
            f"EPA Walkability Index matched {counts['matched']}/{len(colleges)} "
            f"(unmatched={counts['unmatched']})."
        )
        if args.apply and source_rows:
            save_source(supabase, "walkability", source_rows)
            changed = merge_sources(supabase)
            print(f"Saved {len(source_rows)} rows; merged {changed} colleges.")
        return 0

    if args.alltransit_file:
        by_fips = load_alltransit_csv(args.alltransit_file)
        source_rows, counts = match_alltransit(colleges, by_fips)
        print(
            f"AllTransit matched {counts['matched']}/{len(colleges)} "
            f"(unmatched={counts['unmatched']})."
        )
        if args.apply and source_rows:
            save_source(supabase, "walkability", source_rows)
            changed = merge_sources(supabase)
            print(f"Saved {len(source_rows)} rows; merged {changed} colleges.")
        return 0

    counts = Counter()
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for start in range(0, len(colleges), SCORECARD_BATCH_SIZE):
        batch = colleges[start : start + SCORECARD_BATCH_SIZE]
        need_coords = [r for r in batch if r.get("lat") is None or r.get("lon") is None]
        schools = find_scorecard_schools(need_coords) if need_coords else {}
        source_rows = []
        for row in batch:
            slug = row["slug"]
            sc = schools.get(slug) or {}
            lat = row.get("lat") if row.get("lat") is not None else sc.get("lat")
            lon = row.get("lon") if row.get("lon") is not None else sc.get("lon")
            if lat is None or lon is None:
                counts["SKIP"] += 1
                continue
            address = (
                f"{row.get('name', '')}, {row.get('city', '')}, {row.get('state', '')}"
            )
            try:
                parsed = fetch_walkscore(float(lat), float(lon), address)
            except Exception as exc:
                counts["ERROR"] += 1
                print(f"  [ERROR] {slug}: {exc}", flush=True)
                continue
            if not parsed:
                counts["SKIP"] += 1
                continue
            source_rows.append(
                {
                    "college_slug": slug,
                    "data": parsed,
                    "source_url": WALKSCORE_SOURCE_URL,
                    "collected_at": collected_at,
                }
            )
            counts["OK" if args.apply else "DRY"] += 1
        if args.apply and source_rows:
            save_source(supabase, "walkability", source_rows)
            merge_sources(supabase)

    print("Finished:", ", ".join(f"{k} {v}" for k, v in counts.items()) or "nothing")
    return 1 if counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
