"""
CLI runner to enrich existing Supabase `colleges` rows with:
1. Canonical IPEDS UNITID, OPEID, website, enrollment, and student demographics
   from the College Scorecard API.
2. Geographic FIPS codes (state, county, place, CBSA metro) from the US Census
   Geocoder (using lat/lon from College Scorecard).
3. City/county diversity demographics from the US Census ACS 5-year API.

Safe by default: runs in --dry-run mode unless --apply is passed.

Example:
    python -m scripts.crosswalk.enrich_colleges --limit 10 --dry-run
    python -m scripts.crosswalk.enrich_colleges --limit 50 --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv

# Ensure backend root is on sys.path when invoked directly
BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.crosswalk.sources import (  # noqa: E402
    fetch_census_demographics,
    fetch_scorecard_school,
    geocode_coordinates,
)


def enrich_college_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch Scorecard + Census enrichment payload for a single college row."""
    existing_summary = row.get("university_summary") or {}
    if isinstance(existing_summary, str):
        try:
            existing_summary = json.loads(existing_summary)
        except json.JSONDecodeError:
            existing_summary = {}

    scorecard = fetch_scorecard_school(
        ipeds_unitid=row.get("ipeds_unitid"),
        name=row.get("name"),
        city=row.get("city"),
        state=row.get("state"),
        website_url=existing_summary.get("website_url"),
    )
    if not scorecard:
        return {}

    update: Dict[str, Any] = {}
    if scorecard.get("ipeds_unitid"):
        update["ipeds_unitid"] = scorecard["ipeds_unitid"]
    if scorecard.get("opeid"):
        update["opeid"] = scorecard["opeid"]
    if scorecard.get("university_summary"):
        update["university_summary"] = scorecard["university_summary"]

    lat, lon = scorecard.get("lat"), scorecard.get("lon")
    if lat is not None and lon is not None:
        geo = geocode_coordinates(lat, lon)
        if geo:
            update["county_fips"] = geo.county_fips
            # Never overwrite existing place_fips or cbsa_code with None
            if geo.place_fips:
                update["place_fips"] = geo.place_fips
            if geo.cbsa_code:
                update["cbsa_code"] = geo.cbsa_code

            diversity = fetch_census_demographics(geo)
            if diversity:
                existing_a11y = row.get("accessibility_info") or {}
                if isinstance(existing_a11y, str):
                    try:
                        existing_a11y = json.loads(existing_a11y)
                    except json.JSONDecodeError:
                        existing_a11y = {}
                city_overview = dict(existing_a11y.get("city_overview") or {})
                city_overview["diversity"] = diversity
                update["accessibility_info"] = {
                    **existing_a11y,
                    "city_overview": city_overview,
                }

    return update


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Enrich Supabase colleges with Scorecard + Census data."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Max number of colleges to process (default: 10).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview updates without writing to Supabase (default behavior).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write updates to Supabase. Without this flag, runs in dry-run mode.",
    )
    args = parser.parse_args()
    should_apply = bool(args.apply and not args.dry_run)

    supabase = get_supabase()
    table = get_table_name("colleges")
    rows = supabase.table(table).select("*").limit(args.limit).execute().data or []

    print(
        f"Processing {len(rows)} colleges from `{table}` "
        f"({'APPLY' if should_apply else 'DRY RUN'})..."
    )

    updated = 0
    for row in rows:
        slug = row["slug"]
        try:
            payload = enrich_college_row(row)
        except Exception as exc:
            print(f"  [ERROR] {slug}: {exc}")
            continue

        if not payload:
            print(f"  [SKIP]  {slug}: no Scorecard match")
            continue

        if should_apply:
            supabase.table(table).update(payload).eq("slug", slug).execute()
            print(f"  [OK]    {slug}: updated {sorted(payload.keys())}")
        else:
            print(f"  [DRY]   {slug}: would update {sorted(payload.keys())}")
        updated += 1

    print(f"Done. Enriched {updated}/{len(rows)} colleges.")


if __name__ == "__main__":
    main()
