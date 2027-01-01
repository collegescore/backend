"""Load disability community directories and NFB higher-education legal cases.

Reads any combination of these CSV files from one folder (missing files are skipped):

  dcc_centers.csv     UIC National List of Disability Cultural Centers
                      Columns: slug, name, url, established_year, as_of
  dream_chapters.csv  DREAM chapters and disabled student organizations
                      Columns: slug, group_name, kind, url, as_of
  sds_programs.csv    Society for Disability Studies (SDS) program directory
                      Columns: slug, program_name, level, focus, url, as_of
  nfb_cases.csv       NFB higher-education accessibility legal cases & settlements
                      Columns: slug, year, status, topic, summary, url, as_of

Safe by default: previews counts and validates slugs/URLs unless `--apply` is passed,
and refuses to write to the real `colleges` tables unless `--real-tables` is passed.

Examples:
    python -m scripts.community_sources ../community-sources
    USE_TEST_TABLES=false python -m scripts.community_sources ../community-sources --apply --real-tables
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import (  # noqa: E402
    merge_sources,
    remove_others,
    save_source,
)
from scripts.crosswalk.enrich_colleges import load_colleges  # noqa: E402

UIC_DCC_URL = "https://dcc.uic.edu/resources/list-of-dccs/"
DREAM_URL = "https://www.dreamcollegedisability.org/chapters-and-affiliates.html"
SDS_URL = "https://disstudies.org/"
NFB_URL = "https://nfb.org/"

DREAM_KINDS = {"chapter", "affiliate", "student_group"}
SDS_LEVELS = {"undergraduate", "graduate", "both", "certificate"}
SDS_FOCUSES = {"critical", "applied", "mixed", ""}
NFB_STATUSES = {"active", "settled", "ocr_resolution", "consent_decree"}


def _read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _source_row(
    slug: str, data: Dict[str, Any], source_url: str, as_of: date
) -> Dict[str, Any]:
    return {
        "college_slug": slug,
        "data": data,
        "source_url": source_url,
        "collected_at": f"{as_of.isoformat()}T12:00:00+00:00",
    }


def _optional_https_url(raw: Optional[str], context: str) -> Optional[str]:
    val = (raw or "").strip()
    if not val:
        return None
    if not val.startswith(("https://", "http://")):
        raise ValueError(f"{context}: url must start with http:// or https://")
    return val


def _split_slugs(raw: Optional[str]) -> List[str]:
    """Split a slug cell (supporting ';'-separated slugs for cross-college entries)."""
    return [part.strip() for part in (raw or "").split(";") if part.strip()]


def build_dcc_rows(records: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Build college_dcc rows from dcc_centers.csv records (skips blank slugs)."""
    rows: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for rec in records:
        slugs = _split_slugs(rec.get("slug"))
        if not slugs:
            continue
        name = (rec.get("name") or "").strip()
        if not name:
            raise ValueError(f"dcc_centers.csv: {slugs[0]!r} is missing name")
        website = _optional_https_url(rec.get("url"), f"dcc {slugs[0]}")
        as_of = date.fromisoformat((rec.get("as_of") or "").strip())
        data: Dict[str, Any] = {"name": name}
        if website:
            data["website"] = website
        year_raw = (rec.get("established_year") or "").strip()
        if year_raw:
            data["established_year"] = int(year_raw)
        for slug in slugs:
            if slug in seen:
                raise ValueError(f"dcc_centers.csv: duplicate slug {slug!r}")
            seen.add(slug)
            rows.append(_source_row(slug, data, UIC_DCC_URL, as_of))
    return rows


def build_dream_rows(records: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Build college_dream rows (grouped per college) from dream_chapters.csv."""
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    latest_date: Dict[str, date] = {}
    for rec in records:
        slugs = _split_slugs(rec.get("slug"))
        if not slugs:
            continue
        name = (rec.get("group_name") or "").strip()
        if not name:
            raise ValueError(f"dream_chapters.csv: {slugs[0]!r} is missing group_name")
        kind = (rec.get("kind") or "student_group").strip().lower()
        if kind not in DREAM_KINDS:
            raise ValueError(f"dream {slugs[0]}: kind must be in {sorted(DREAM_KINDS)}")
        url = _optional_https_url(rec.get("url"), f"dream {slugs[0]}")
        as_of = date.fromisoformat((rec.get("as_of") or "").strip())
        entry: Dict[str, Any] = {"name": name, "kind": kind}
        if url:
            entry["url"] = url
        for slug in slugs:
            grouped[slug].append(dict(entry))
            latest_date[slug] = max(latest_date.get(slug, as_of), as_of)

    return [
        _source_row(slug, {"groups": groups}, DREAM_URL, latest_date[slug])
        for slug, groups in sorted(grouped.items())
    ]


def build_sds_rows(records: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Build college_sds rows (grouped per college) from sds_programs.csv."""
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    latest_date: Dict[str, date] = {}
    for rec in records:
        slugs = _split_slugs(rec.get("slug"))
        if not slugs:
            continue
        name = (rec.get("program_name") or "").strip()
        if not name:
            raise ValueError(f"sds_programs.csv: {slugs[0]!r} is missing program_name")
        level = (rec.get("level") or "").strip().lower()
        if level not in SDS_LEVELS:
            raise ValueError(f"sds {slugs[0]}: level must be in {sorted(SDS_LEVELS)}")
        focus = (rec.get("focus") or "").strip().lower()
        if focus not in SDS_FOCUSES:
            raise ValueError(
                f"sds {slugs[0]}: focus must be in critical, applied, mixed"
            )
        url = _optional_https_url(rec.get("url"), f"sds {slugs[0]}")
        as_of = date.fromisoformat((rec.get("as_of") or "").strip())
        entry: Dict[str, Any] = {"name": name, "level": level}
        if focus:
            entry["focus"] = focus
        if url:
            entry["url"] = url
        for slug in slugs:
            grouped[slug].append(dict(entry))
            latest_date[slug] = max(latest_date.get(slug, as_of), as_of)

    return [
        _source_row(slug, {"programs": programs}, SDS_URL, latest_date[slug])
        for slug, programs in sorted(grouped.items())
    ]


def build_nfb_case_rows(records: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Build college_nfb_cases rows (grouped per college) from nfb_cases.csv."""
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    latest_date: Dict[str, date] = {}
    for rec in records:
        slugs = _split_slugs(rec.get("slug"))
        if not slugs:
            continue
        topic = (rec.get("topic") or "").strip()
        summary = (rec.get("summary") or "").strip()
        if not topic or not summary:
            raise ValueError(
                f"nfb_cases.csv: {slugs[0]!r} is missing topic or summary"
            )
        year = int((rec.get("year") or "").strip())
        status = (rec.get("status") or "").strip().lower()
        if status not in NFB_STATUSES:
            raise ValueError(
                f"nfb {slugs[0]}: status must be in {sorted(NFB_STATUSES)}"
            )
        url = _optional_https_url(rec.get("url"), f"nfb {slugs[0]}")
        if not url:
            raise ValueError(f"nfb {slugs[0]}: url is required")
        as_of = date.fromisoformat((rec.get("as_of") or "").strip())
        entry = {
            "year": year,
            "status": status,
            "topic": topic,
            "summary": summary,
            "url": url,
        }
        for slug in slugs:
            grouped[slug].append(dict(entry))
            latest_date[slug] = max(latest_date.get(slug, as_of), as_of)

    rows = []
    for slug, cases in sorted(grouped.items()):
        cases.sort(key=lambda c: c["year"], reverse=True)
        rows.append(_source_row(slug, {"cases": cases}, NFB_URL, latest_date[slug]))
    return rows


_LOADERS: List[Tuple[str, str, Any]] = [
    ("dcc", "dcc_centers.csv", build_dcc_rows),
    ("dream", "dream_chapters.csv", build_dream_rows),
    ("sds", "sds_programs.csv", build_sds_rows),
    ("nfb_cases", "nfb_cases.csv", build_nfb_case_rows),
]


def load_folder(folder: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Read and validate whichever community CSVs exist in `folder`."""
    loaded: Dict[str, List[Dict[str, Any]]] = {}
    for source, filename, builder in _LOADERS:
        path = folder / filename
        if path.exists():
            loaded[source] = builder(_read_csv(path))
    return loaded


def unknown_slugs(
    loaded: Dict[str, List[Dict[str, Any]]], known: Set[str]
) -> Dict[str, List[str]]:
    """Return {source: [slugs not in colleges]}."""
    missing: Dict[str, List[str]] = {}
    for source, rows in loaded.items():
        bad = sorted({r["college_slug"] for r in rows} - known)
        if bad:
            missing[source] = bad
    return missing


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Load DCC, DREAM, SDS, and NFB CSV files into Supabase."
    )
    parser.add_argument("folder", type=Path, help="Folder containing the CSV files.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview counts without writing to Supabase (default).",
    )
    mode.add_argument("--apply", action="store_true", help="Write to Supabase.")
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Allow --apply to write to the real colleges tables.",
    )
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    loaded = load_folder(args.folder)
    if not loaded:
        print(f"No recognized CSV files found in {args.folder}.")
        return 1

    supabase = get_supabase()
    known = {row["slug"] for row in load_colleges(supabase, table)}
    missing = unknown_slugs(loaded, known)
    if missing:
        for source, slugs in missing.items():
            print(f"Unknown slugs in {source}: {', '.join(slugs)}", file=sys.stderr)
        return 1

    for source, rows in loaded.items():
        print(f"{source}: {len(rows)} colleges")

    if args.apply:
        for source, rows in loaded.items():
            save_source(supabase, source, rows)
            removed = remove_others(supabase, source, {r["college_slug"] for r in rows})
            if removed:
                print(f"{source}: removed {len(removed)} colleges no longer listed")
        changed = merge_sources(supabase)
        print(f"Merged {changed} colleges.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
