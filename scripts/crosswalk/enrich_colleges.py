"""
CLI runner to enrich existing Supabase `colleges` rows with:
1. Canonical IPEDS UNITID, OPEID, website, enrollment, and student demographics
   from the College Scorecard API.
2. Geographic FIPS codes (state, county, place, CBSA metro) from the US Census
   Geocoder (using lat/lon from College Scorecard).
3. City/county diversity demographics from the US Census ACS 5-year API.

Data goes in the college_scorecard and college_census tables, and is then merged into
colleges (see migrations/002_college_sources.sql, which must be run first).

Safe by default: previews changes unless --apply is passed, and refuses to write
to the real `colleges` table unless --real-tables is passed too.

Colleges that already have this data are skipped, so an interrupted run can be
continued by running the same command again.

Example:
    python -m scripts.crosswalk.enrich_colleges --limit 10
    python -m scripts.crosswalk.enrich_colleges --all --apply
    python -m scripts.crosswalk.enrich_colleges --all --apply --real-tables
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

# Ensure backend root is on sys.path when invoked directly
BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import merge_sources, save_source  # noqa: E402
from scripts.crosswalk.sources import (  # noqa: E402
    SCORECARD_BATCH_SIZE,
    CensusDemographics,
    GeoIdentifiers,
    fetch_scorecard_school,
    fetch_scorecard_schools_by_id,
    geocode_coordinates,
)

# Supabase returns at most 1,000 rows per request by default
PAGE_SIZE = 1000
# Stay gentle on the free Census geocoder
GEOCODER_WORKERS = 4


def _as_dict(value: Any) -> Dict[str, Any]:
    """Read a JSON column that may be stored as an object, a string, or null."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return value if isinstance(value, dict) else {}


def unitid_for(row: Dict[str, Any]) -> Optional[str]:
    """The college's UNITID. `colleges.id` was imported from Scorecard's id."""
    value = row.get("ipeds_unitid") or row.get("id")
    return str(value) if value else None


def is_enriched(row: Dict[str, Any]) -> bool:
    return bool(_as_dict(row.get("university_summary")) and row.get("county_fips"))


def load_colleges(supabase: Any, table: str) -> List[Dict[str, Any]]:
    """Load every row, in a stable order, one page at a time."""
    rows: List[Dict[str, Any]] = []
    while True:
        page = (
            supabase.table(table)
            .select("*")
            .order("slug")
            .range(len(rows), len(rows) + PAGE_SIZE - 1)
            .execute()
            .data
            or []
        )
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows


def find_scorecard_schools(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Return {slug: Scorecard school}, by ID where known and otherwise by name."""
    by_id = fetch_scorecard_schools_by_id(
        unitid for unitid in map(unitid_for, rows) if unitid
    )
    schools: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        unitid = unitid_for(row)
        school = (
            by_id.get(unitid)
            if unitid
            else fetch_scorecard_school(
                name=row.get("name"),
                city=row.get("city"),
                state=row.get("state"),
                website_url=_as_dict(row.get("university_summary")).get("website_url"),
            )
        )
        if school:
            schools[row["slug"]] = school
    return schools


def build_update(
    row: Dict[str, Any], school: Dict[str, Any], census: CensusDemographics
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """One college's new ID columns, and its data for each source's table."""
    columns: Dict[str, Any] = {"ipeds_unitid": school["ipeds_unitid"]}
    if school.get("opeid"):
        columns["opeid"] = school["opeid"]
    data = {
        "scorecard": {
            # Keep earlier values that Scorecard no longer provides
            **_as_dict(row.get("university_summary")),
            **{k: v for k, v in school["university_summary"].items() if v is not None},
        }
    }

    lat, lon = school.get("lat"), school.get("lon")
    geo = geocode_coordinates(lat, lon) if lat is not None and lon is not None else None
    if not geo:
        return columns, data

    columns["county_fips"] = geo.county_fips
    # Never overwrite existing place_fips or cbsa_code with None
    if geo.place_fips:
        columns["place_fips"] = geo.place_fips
    if geo.cbsa_code:
        columns["cbsa_code"] = geo.cbsa_code

    diversity = census.lookup(geo)
    if diversity:
        data["census"] = diversity
    return columns, data


def geo_from_row(row: Dict[str, Any]) -> Optional[GeoIdentifiers]:
    """Build GeoIdentifiers from already-saved FIPS columns on a college row."""
    county_fips = str(row.get("county_fips") or "").strip()
    if len(county_fips) != 5 or not county_fips.isdigit():
        return None
    place_raw = str(row.get("place_fips") or "").strip()
    place_fips = place_raw.zfill(5) if place_raw and place_raw.isdigit() else None
    cbsa_raw = str(row.get("cbsa_code") or "").strip() or None
    return GeoIdentifiers(
        state_fips=county_fips[:2],
        county_fips=county_fips,
        place_fips=place_fips,
        cbsa_code=cbsa_raw,
    )


def enrich_census_only(
    supabase: Any, rows: List[Dict[str, Any]], apply: bool
) -> Counter:
    """Refresh Census diversity + DHH data using saved FIPS codes (no geocoder)."""
    census = CensusDemographics()
    counts: Counter = Counter()
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    source_rows: List[Dict[str, Any]] = []

    for row in rows:
        slug = row["slug"]
        geo = geo_from_row(row)
        if not geo:
            counts["SKIP"] += 1
            continue
        try:
            values = census.lookup(geo)
        except Exception as exc:
            counts["ERROR"] += 1
            print(f"  [ERROR] {slug}: {exc}", flush=True)
            continue
        if not values:
            counts["SKIP"] += 1
            continue
        source_rows.append(
            {
                "college_slug": slug,
                "data": values,
                "collected_at": collected_at,
            }
        )
        counts["OK" if apply else "DRY"] += 1

    if apply and source_rows:
        save_source(supabase, "census", source_rows)
        merge_sources(supabase)
    return counts


def enrich(
    supabase: Any, table: str, rows: List[Dict[str, Any]], apply: bool
) -> Counter:
    """Enrich the rows, saving and merging each batch as soon as it is ready."""
    census = CensusDemographics()
    counts: Counter = Counter()

    def report(status: str, slug: str, detail: str) -> None:
        counts[status] += 1
        print(f"  [{status}] {slug}: {detail}", flush=True)

    with ThreadPoolExecutor(max_workers=GEOCODER_WORKERS) as pool:
        for start in range(0, len(rows), SCORECARD_BATCH_SIZE):
            batch = rows[start : start + SCORECARD_BATCH_SIZE]
            schools = find_scorecard_schools(batch)
            jobs = {}
            for row in batch:
                slug, school = row["slug"], schools.get(row["slug"])
                if not school:
                    report("SKIP", slug, "no Scorecard match")
                elif school.get("state") != row.get("state"):
                    report("REVIEW", slug, f"ID belongs to {school.get('name')}")
                else:
                    jobs[pool.submit(build_update, row, school, census)] = slug

            collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            source_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for job in as_completed(jobs):
                slug = jobs[job]
                try:
                    columns, data = job.result()
                    if apply:
                        supabase.table(table).update(columns).eq("slug", slug).execute()
                except Exception as exc:
                    report("ERROR", slug, str(exc))
                    continue
                for source, values in data.items():
                    source_rows[source].append(
                        {
                            "college_slug": slug,
                            "data": values,
                            "collected_at": collected_at,
                        }
                    )
                found = ", ".join(sorted([*columns, *data]))
                report("OK" if apply else "DRY", slug, found)
            if apply and source_rows:
                for source, new_rows in source_rows.items():
                    save_source(supabase, source, new_rows)
                merge_sources(supabase)
            print(f"{min(start + len(batch), len(rows))}/{len(rows)} done", flush=True)
    return counts


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Enrich Supabase colleges with Scorecard + Census data."
    )
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Max number of colleges to process (default: 10).",
    )
    amount.add_argument("--all", action="store_true", help="Process every college.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview updates without writing to Supabase (default behavior).",
    )
    mode.add_argument("--apply", action="store_true", help="Write updates to Supabase.")
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Allow --apply to write to the real colleges table.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Also update colleges that already have this data.",
    )
    parser.add_argument(
        "--census-only",
        action="store_true",
        help="Refresh Census diversity + DHH data only, using saved FIPS codes.",
    )
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    if args.census_only:
        rows = [r for r in colleges if geo_from_row(r) is not None]
    else:
        rows = [r for r in colleges if args.refresh or not is_enriched(r)]
    print(f"{len(colleges)} colleges in `{table}`, {len(rows)} to enrich.")
    if not args.all:
        rows = rows[: args.limit]
    print(f"Processing {len(rows)} ({'APPLY' if args.apply else 'DRY RUN'})...")

    if args.census_only:
        counts = enrich_census_only(supabase, rows, args.apply)
    else:
        counts = enrich(supabase, table, rows, args.apply)
    print("Finished:", ", ".join(f"{k} {v}" for k, v in counts.items()) or "nothing")
    return 1 if counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
