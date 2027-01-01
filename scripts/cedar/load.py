"""
Match saved CeDaR pages to our colleges, and optionally save the details.

Writes a spreadsheet of every match to check. Only confident matches are saved. To
approve or correct an uncertain match, put its CeDaR address and our college's slug
in a CSV with the columns cedar_url,college_slug and pass it with --matches.

CeDaR's data goes in its own table, college_cedar, and is then merged into colleges
(see migrations/002_college_sources.sql). Details entered by people win over CeDaR's.
Always pass the folder with ALL saved pages: a college's saved data is replaced.

Example:
    python -m scripts.cedar.load ../cedar
    python -m scripts.cedar.load ../cedar --apply --checked 2019-01-01
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from dotenv import load_dotenv

from app.db import get_supabase, get_table_name
from scripts.cedar.pages import CedarCollege, parse_page
from scripts.college_sources import merge_sources, save_source
from scripts.crosswalk.enrich_colleges import load_colleges
from scripts.crosswalk.matcher import (
    CanonicalCollege,
    CrosswalkMatch,
    ExternalRecord,
    build_crosswalk,
    normalize_name,
    write_crosswalk_csv,
)


def read_pages(folder: Path) -> Dict[str, CedarCollege]:
    """All colleges in the saved pages. A college's own page beats a list."""
    found: Dict[str, CedarCollege] = {}
    for path in sorted(p for p in folder.rglob("*.htm*") if p.is_file()):
        if any(parent.name.endswith("_files") for parent in path.parents):
            continue
        for college in parse_page(path.read_text(encoding="utf-8", errors="replace")):
            earlier = found.get(college.url)
            if earlier:
                college.accessibility_info = {
                    **earlier.accessibility_info,
                    **college.accessibility_info,
                }
                college.website = college.website or earlier.website
                college.address = college.address or earlier.address
                college.has_details = college.has_details or earlier.has_details
            found[college.url] = college
    return found


def match_colleges(
    cedar: Iterable[CedarCollege], rows: List[Dict[str, Any]]
) -> List[CrosswalkMatch]:
    """Match within each state, which is faster and rules out most namesakes."""
    by_state: Dict[str, List[CanonicalCollege]] = defaultdict(list)
    for row in rows:
        by_state[row.get("state") or ""].append(
            CanonicalCollege(
                ipeds_unitid=str(row.get("ipeds_unitid") or row.get("id") or ""),
                slug=row["slug"],
                name=row["name"],
                city=row.get("city") or "",
                state=row.get("state") or "",
                website_url=row.get("inst_url"),
            )
        )
    matches = []
    for college in cedar:
        candidates = by_state[college.state]
        # The same name and city is certain, even beside a similarly named campus
        exact = [
            c
            for c in candidates
            if normalize_name(c.name) == normalize_name(college.name)
            and c.city.lower() == college.city.lower()
        ]
        record = ExternalRecord(
            external_id=college.url,
            name=college.name,
            state=college.state,
            city=college.city,
            website_url=college.website,
        )
        matches += build_crosswalk(
            exact if len(exact) == 1 else candidates,
            [record],
        )
    return matches


def accepted_matches(
    matches: List[CrosswalkMatch], approved: Dict[str, str]
) -> Dict[str, str]:
    """{cedar_url: college_slug} for matches that are safe to save."""
    chosen = {
        m.external_id: m.college_slug for m in matches if m.status == "auto_accepted"
    }
    chosen.update(approved)
    uses = Counter(chosen.values())
    # Two CeDaR records claiming one college means that at least one is wrong
    return {url: slug for url, slug in chosen.items() if uses[slug] == 1}


def accepted_match_pairs(
    matches: List[CrosswalkMatch], approved: Dict[str, List[str]]
) -> List[tuple[str, str]]:
    """List of (cedar_url, college_slug) pairs safe to save.

    One CeDaR record may be approved for multiple campus/variation slugs, while
    a single college_slug claimed by two different CeDaR records is still skipped.
    """
    chosen: Dict[str, List[str]] = {
        m.external_id: [m.college_slug]
        for m in matches
        if m.status == "auto_accepted" and m.college_slug
    }
    for url, slugs in approved.items():
        clean = list(dict.fromkeys(s for s in slugs if s))
        if clean:
            chosen[url] = clean
    slug_owners: Dict[str, set[str]] = defaultdict(set)
    for url, slugs in chosen.items():
        for slug in slugs:
            slug_owners[slug].add(url)
    return [
        (url, slug)
        for url, slugs in chosen.items()
        for slug in slugs
        if len(slug_owners[slug]) == 1
    ]


def source_row(slug: str, college: CedarCollege, checked: date) -> Dict[str, Any]:
    """checked: when CeDaR's answers were last checked, not when we saved the page."""
    return {
        "college_slug": slug,
        "data": college.accessibility_info,
        "source_url": college.url,
        # Noon UTC is the same day in every US state
        "collected_at": f"{checked.isoformat()}T12:00:00+00:00",
    }


def read_approved(path: Optional[Path]) -> Dict[str, str]:
    if not path:
        return {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return {r["cedar_url"]: r["college_slug"] for r in csv.DictReader(handle)}


def read_approved_multi(path: Optional[Path]) -> Dict[str, List[str]]:
    """Read approved-matches.csv allowing multiple college_slug rows per cedar_url."""
    if not path:
        return {}
    grouped: Dict[str, List[str]] = defaultdict(list)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for r in csv.DictReader(handle):
            url = (r.get("cedar_url") or "").strip()
            slug = (r.get("college_slug") or "").strip()
            if url and slug and slug not in grouped[url]:
                grouped[url].append(slug)
    return dict(grouped)


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Load saved CeDaR pages.")
    parser.add_argument("folder", type=Path, help="Folder of saved pages.")
    parser.add_argument("--matches", type=Path, help="CSV of matches you approved.")
    parser.add_argument("--apply", action="store_true", help="Save to Supabase.")
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Allow --apply to write to the real colleges table.",
    )
    parser.add_argument(
        "--checked",
        type=date.fromisoformat,
        help="When CeDaR last checked its answers, e.g. 2019-01-01. Needed to --apply.",
    )
    args = parser.parse_args()

    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")
    if args.apply and not args.checked:
        parser.error("--apply needs --checked, which the college pages show")
    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    cedar = read_pages(args.folder)
    detailed = sum(c.has_details for c in cedar.values())
    print(f"{len(cedar)} colleges in the saved pages, {detailed} with full answers.")

    supabase = get_supabase()
    rows = {row["slug"]: row for row in load_colleges(supabase, table)}
    matches = match_colleges(cedar.values(), list(rows.values()))
    report = args.folder / f"matches-{table}.csv"
    write_crosswalk_csv(matches, report)
    print(f"Matched against `{table}`:", dict(Counter(m.status for m in matches)))
    print(f"Check the matches in {report}")

    counts: Counter[str] = Counter()
    accepted_pairs = accepted_match_pairs(matches, read_approved_multi(args.matches))
    accepted_urls = {url for url, _ in accepted_pairs}
    for match in matches:
        if match.status == "auto_accepted" and match.external_id not in accepted_urls:
            counts["skipped duplicate"] += 1
            print(f"  Two records match {match.college_slug}: {match.external_id}")
    new_rows = []
    for url, slug in accepted_pairs:
        if slug not in rows or url not in cedar:
            counts["unknown"] += 1
            print(f"  Unknown address or slug in --matches: {url}, {slug}")
            continue
        new_rows.append(source_row(slug, cedar[url], args.checked or date.today()))
    counts["saved" if args.apply else "would save"] = len(new_rows)
    if args.apply and new_rows:
        save_source(supabase, "cedar", new_rows)
        counts["colleges updated by merge"] = merge_sources(supabase)
    print("Finished:", ", ".join(f"{k} {v}" for k, v in counts.items()) or "nothing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
