"""Load IPEDS Institutional Characteristics (IC) disability & student support data
into `college_ipeds_ic`.

Captures per-college fields anchored by `ipeds_unitid` (`UNITID`):
  - `DISAB` / `DISABPCT`: undergraduates formally registered with Disability Services
  - `ROOM`: on-campus housing availability
  - `DISTCRS` / `DISTPGS` / `DISTNCED`: distance / online learning availability
  - `STUSRV1`, `STUSRV2`, `STUSRV8`: remedial services, academic/career counseling,
    and on-campus day care

Downloads the official NCES IPEDS `IC{year}.zip` file directly (or reads a local
CSV via `--csv`). Safe by default: previews without writing unless `--apply` is
passed, and refuses to write to the real tables unless `--real-tables` is passed.

Examples:
    python -m scripts.ipeds_ic --year 2023 --limit 20
    USE_TEST_TABLES=false python -m scripts.ipeds_ic --year 2023 --apply --real-tables
    USE_TEST_TABLES=false python -m scripts.ipeds_ic --csv ./IC2023.csv --year 2023 --apply --real-tables
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import requests
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import merge_sources, save_source  # noqa: E402

IPEDS_IC_ZIP_URL = "https://nces.ed.gov/ipeds/datacenter/data/IC{year}.zip"
IPEDS_SOURCE_URL = "https://nces.ed.gov/ipeds/use-the-data"


def _clean_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    text = str(val).strip()
    if not text or text in (".", "-1", "-2", "-3"):
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _clean_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    text = str(val).strip()
    if not text or text in (".", "-1", "-2", "-3"):
        return None
    try:
        parsed = float(text)
        return round(parsed, 1) if parsed >= 0 else None
    except ValueError:
        return None


def _yes_flag(val: Any) -> Optional[bool]:
    code = _clean_int(val)
    if code == 1:
        return True
    if code == 2:
        return False
    return None


def parse_ipeds_ic_row(
    row: Dict[str, Any], year: int
) -> Optional[tuple[int, Dict[str, Any]]]:
    """Parse a single IPEDS IC CSV row into (unitid, payload)."""
    # Normalize keys to uppercase so both NCES CSVs and API exports work
    upper = {str(k).strip().upper(): v for k, v in row.items() if k is not None}
    unitid = _clean_int(upper.get("UNITID"))
    if not unitid:
        return None

    payload: Dict[str, Any] = {"year": year}

    # Formal undergraduate disability registration:
    # DISAB: 1 = 3 percent or less, 2 = More than 3 percent
    disab_code = _clean_int(upper.get("DISAB"))
    disab_pct = _clean_float(upper.get("DISABPCT"))
    if disab_code == 1:
        payload["disabled_undergrad_indicator"] = "3_or_less"
        payload["disabled_undergrad_label"] = "3% or less"
    elif disab_code == 2:
        payload["disabled_undergrad_indicator"] = "more_than_3"
        if disab_pct is not None:
            payload["disabled_undergrad_pct"] = disab_pct
            pct_str = (
                f"{int(disab_pct)}%" if disab_pct.is_integer() else f"{disab_pct:.1f}%"
            )
            payload["disabled_undergrad_label"] = pct_str
        else:
            payload["disabled_undergrad_label"] = "More than 3%"
    elif disab_pct is not None:
        payload["disabled_undergrad_indicator"] = (
            "more_than_3" if disab_pct > 3 else "3_or_less"
        )
        payload["disabled_undergrad_pct"] = disab_pct
        pct_str = (
            f"{int(disab_pct)}%" if disab_pct.is_integer() else f"{disab_pct:.1f}%"
        )
        payload["disabled_undergrad_label"] = pct_str

    # On-campus housing (ROOM: 1 = Yes, 2 = No)
    housing = _yes_flag(upper.get("ROOM"))
    if housing is not None:
        payload["offers_on_campus_housing"] = housing

    # Distance / online learning
    dist_courses = _yes_flag(upper.get("DISTCRS"))
    if dist_courses is not None:
        payload["offers_distance_courses"] = dist_courses

    dist_programs = _yes_flag(upper.get("DISTPGS"))
    if dist_programs is not None:
        payload["offers_distance_programs"] = dist_programs

    exclusively_dist = _yes_flag(upper.get("DISTNCED"))
    if exclusively_dist is not None:
        payload["exclusively_distance"] = exclusively_dist

    # Student support services
    remedial = _yes_flag(upper.get("STUSRV1"))
    if remedial is not None:
        payload["offers_remedial_services"] = remedial

    counseling = _yes_flag(upper.get("STUSRV2"))
    if counseling is not None:
        payload["offers_academic_counseling"] = counseling

    daycare = _yes_flag(upper.get("STUSRV8"))
    if daycare is not None:
        payload["offers_on_campus_daycare"] = daycare

    # Keep only rows that have at least one actual data field beyond `year`
    if len(payload) <= 1:
        return None
    return unitid, payload


def load_ipeds_ic_from_csv(path: Path, year: int) -> Dict[int, Dict[str, Any]]:
    records: Dict[int, Dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            parsed = parse_ipeds_ic_row(row, year)
            if parsed:
                records[parsed[0]] = parsed[1]
    return records


def download_ipeds_ic(year: int, timeout: int = 60) -> Dict[int, Dict[str, Any]]:
    url = IPEDS_IC_ZIP_URL.format(year=year)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    records: Dict[int, Dict[str, Any]] = {}
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            raise RuntimeError(f"No CSV found inside {url}")
        with zf.open(csv_names[0]) as raw:
            text_stream = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            for row in csv.DictReader(text_stream):
                parsed = parse_ipeds_ic_row(row, year)
                if parsed:
                    records[parsed[0]] = parsed[1]
    return records


def load_colleges_with_unitid(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    supabase = get_supabase()
    table = get_table_name("colleges")
    colleges: List[Dict[str, Any]] = []
    offset = 0
    page_size = 1000
    while True:
        query = (
            supabase.table(table)
            .select("slug, name, ipeds_unitid")
            .not_.is_("ipeds_unitid", "null")
            .order("slug")
            .range(offset, offset + page_size - 1)
        )
        rows = query.execute().data or []
        colleges.extend(rows)
        if len(rows) < page_size or (limit and len(colleges) >= limit):
            break
        offset += page_size
    return colleges[:limit] if limit else colleges


def main(argv: Optional[Iterable[str]] = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Load IPEDS Institutional Characteristics (IC) data into college_ipeds_ic."
    )
    parser.add_argument("--year", type=int, default=2023, help="IPEDS survey year")
    parser.add_argument("--csv", type=Path, help="Local IC{year}.csv file (optional)")
    parser.add_argument("--limit", type=int, help="Limit number of colleges processed")
    parser.add_argument(
        "--apply", action="store_true", help="Write matched rows to Supabase"
    )
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Required together with --apply when USE_TEST_TABLES=false",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.apply and not args.real_tables:
        from app.db import using_test_tables

        if not using_test_tables():
            print("Refusing to write to real tables without --real-tables.")
            return 2

    records = (
        load_ipeds_ic_from_csv(args.csv, args.year)
        if args.csv
        else download_ipeds_ic(args.year)
    )
    colleges = load_colleges_with_unitid(limit=args.limit)
    matched: List[tuple[str, Dict[str, Any]]] = []
    for college in colleges:
        unitid = _clean_int(college.get("ipeds_unitid"))
        if unitid and unitid in records:
            matched.append((college["slug"], records[unitid]))

    print(
        f"IPEDS IC {args.year}: {len(records)} institutions loaded, "
        f"{len(matched)}/{len(colleges)} colleges matched."
    )
    for slug, payload in matched[:5]:
        print(f"  {slug}: {payload}")

    if not args.apply:
        print("Preview only (pass --apply to write).")
        return 0

    supabase = get_supabase()
    collected_at = datetime.now(timezone.utc).isoformat()
    rows = [
        {
            "college_slug": slug,
            "data": payload,
            "source_url": IPEDS_SOURCE_URL,
            "collected_at": collected_at,
        }
        for slug, payload in matched
    ]
    save_source(supabase, "ipeds_ic", rows)
    changed = merge_sources(supabase)
    print(f"Saved {len(rows)} college_ipeds_ic rows; merged {changed} colleges.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
