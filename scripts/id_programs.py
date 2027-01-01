"""
Load the lists of programs for students with intellectual disabilities.

Reads these files from one folder:
  *.html             Federal Student Aid's page, saved from a browser (CTP_URL below)
  ctp_matches.csv    Which of our colleges each one on that page is
  *.html             Think College's directory, every page of results, also saved.
                     Include the results for "Remove programs that ONLY serve
                     students in high school": any program not in them is left out
  thinkcollege_matches.csv  Which colleges each of its programs is at. Leave the slug
                     empty for a program to skip, e.g. one that is at no college of ours.
                     To add a campus that we don't list, also fill in new_name, new_city,
                     new_state and parent_slug (the college it is part of)
  ihea_programs.csv  The IHEA Council's programs, typed in from IHEA_URL

Anything new on a page has to be added to its matches file first. Until then nothing can
be saved: this prints what to add. A college that is no longer on a list is removed from
the site, except while some of Think College's pages are missing.

Example:
    python -m scripts.id_programs ../cpeds
    python -m scripts.id_programs ../cpeds --apply
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date, datetime
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from dotenv import load_dotenv

from app.db import get_supabase, get_table_name
from scripts.cedar.load import match_colleges
from scripts.cedar.pages import _STATES, CedarCollege
from scripts.college_sources import merge_sources, remove_others, save_source
from scripts.crosswalk.enrich_colleges import load_colleges
from scripts import thinkcollege

CTP_URL = (
    "https://studentaid.gov/understand-aid/eligibility/requirements/"
    "intellectual-disabilities"
)
CTP_HEADING = "CTP Programs Approved To Participate"
IHEA_URL = "https://www.iheacouncil.org/"
IHEA_STATUSES = {"accredited", "candidate"}
NEW_CAMPUS_COLUMNS = (
    "new_name",
    "new_city",
    "new_state",
    "new_website",
    "new_type",
    "parent_slug",
)
# The list had 176 in 2025. Far fewer means that the page was not read properly.
FEWEST_EXPECTED = 100

Listing = Tuple[str, str]  # Name and state, as the page gives them


def read_ctp_page(html: str) -> Tuple[date, Dict[Listing, str]]:
    """The list's own date, and the city of each college on it ("" if not given)."""
    start = html.find(CTP_HEADING)
    dated = re.search(r"As of (\w+ \d{1,2}, \d{4})", html[max(start, 0) :])
    if start < 0 or not dated:
        raise ValueError("Could not find the list of CTP programs and its date")
    section = html[start : start + dated.start()]

    listed: Dict[Listing, str] = {}
    state, current = "", None
    for tag, body in re.findall(r"(?s)<(h2|h3|p)\b[^>]*>(.*?)</\1>", section):
        text = " ".join(unescape(re.sub(r"<[^>]+>", "", body)).split())
        if tag == "h2" and text:
            if text not in _STATES:
                raise ValueError(f"Expected the name of a state, not {text!r}")
            state, current = _STATES[text], None
        elif tag == "h3" and text:
            current = (text, state)
            if current in listed:
                raise ValueError(f"{text} is listed twice in {state}")
            listed[current] = ""
        elif tag == "p" and current and ", " in text:
            listed[current] = text.rsplit(", ", 1)[0]
    return datetime.strptime(dated.group(1), "%B %d, %Y").date(), listed


def find_ctp_page(folder: Path) -> str:
    """The saved page with the list. The folder can hold other saved pages too."""
    pages = {
        path.name: path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(folder.glob("*.html"))
    }
    found = {name: html for name, html in pages.items() if CTP_HEADING in html}
    if len(found) != 1:
        raise ValueError(
            f"{folder} should have one saved page with the list of CTP programs, "
            f"not {len(found)}: {', '.join(found) or 'none'}"
        )
    return next(iter(found.values()))


def read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def source_row(
    slug: str, data: Dict[str, Any], source_url: str, as_of: date
) -> Dict[str, Any]:
    return {
        "college_slug": slug,
        "data": data,
        "source_url": source_url,
        # Noon UTC is the same day in every US state
        "collected_at": f"{as_of.isoformat()}T12:00:00+00:00",
    }


def ctp_rows(
    as_of: date, listed: Dict[Listing, str], matches: List[Dict[str, str]]
) -> Tuple[List[Dict[str, Any]], List[Listing]]:
    """Rows to save, and the colleges on the page that have no match yet."""
    slugs = {(m["ctp_name"], m["ctp_state"]): m["slug"].strip() for m in matches}
    rows = [
        source_row(slugs[listing], {"listed_as": listing[0]}, CTP_URL, as_of)
        for listing in listed
        if slugs.get(listing)
    ]
    return rows, [listing for listing in listed if not slugs.get(listing)]


def ihea_rows(programs: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    rows = []
    for program in programs:
        if program["status"] not in IHEA_STATUSES:
            raise ValueError(f"{program['slug']}: status must be in {IHEA_STATUSES}")
        if not program["url"].startswith("https://"):
            raise ValueError(f"{program['slug']}: url must start with https://")
        data = {"program": program["program"], "status": program["status"]}
        as_of = date.fromisoformat(program["as_of"])
        rows.append(source_row(program["slug"], data, program["url"], as_of))
    return rows


def new_campuses(
    matches: List[Dict[str, str]], known: Set[str]
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Campuses to add to our colleges, as the CeDaR review tool does, and problems."""
    campuses: Dict[str, Dict[str, Any]] = {}
    problems = []
    for match in matches:
        new = {key: (match.get(key) or "").strip() for key in NEW_CAMPUS_COLUMNS}
        slug = match["slug"].strip()
        if not new["new_name"] or slug in known:
            continue  # Not a new campus, or already added by an earlier run
        row: Dict[str, Any] = {
            "slug": slug,
            "name": new["new_name"],
            "city": new["new_city"],
            "state": new["new_state"],
            "parent_slug": new["parent_slug"],
        }
        if not all(row.values()) or not re.fullmatch(r"[a-z0-9-]+", slug):
            problems.append(f"New campus {new['new_name']}: some details are missing")
        elif row["parent_slug"] not in known:
            problems.append(f"New campus {slug}: no college is {row['parent_slug']}")
        if new["new_website"]:
            row["inst_url"] = new["new_website"]
        if new["new_type"]:
            row["university_type"] = new["new_type"]
        if campuses.setdefault(slug, row) != row:
            problems.append(f"New campus {slug} is described in two different ways")
    return list(campuses.values()), problems


def find_problems(name: str, rows: List[Dict[str, Any]], known: Set[str]) -> List[str]:
    slugs = [row["college_slug"] for row in rows]
    return [f"{name}: no college has the slug {s}" for s in slugs if s not in known] + [
        f"{name}: two rows are for {s}"
        for s in sorted(set(slugs))
        if slugs.count(s) > 1
    ]


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Load the lists of ID programs.")
    parser.add_argument("folder", type=Path, help="Folder with the three files.")
    parser.add_argument("--apply", action="store_true", help="Save to Supabase.")
    parser.add_argument(
        "--real-tables",
        action="store_true",
        help="Allow --apply to write to the real colleges table.",
    )
    parser.add_argument(
        "--think-college-saved",
        type=date.fromisoformat,
        required=True,
        metavar="YYYY-MM-DD",
        help="The day you saved Think College's pages. They give no date themselves.",
    )
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    as_of, listed = read_ctp_page(find_ctp_page(args.folder))
    print(f"CTP list: {len(listed)} colleges, as of {as_of}.")
    if len(listed) < FEWEST_EXPECTED:
        parser.error(
            "that is too few, so the page may have changed. Nothing was saved."
        )
    ctp, unmatched = ctp_rows(as_of, listed, read_csv(args.folder / "ctp_matches.csv"))
    ihea = ihea_rows(read_csv(args.folder / "ihea_programs.csv"))
    print(f"IHEA Council: {len(ihea)} programs.")
    programs, missing, high_school = thinkcollege.read_pages(args.folder)
    tc_matches = read_csv(args.folder / "thinkcollege_matches.csv")
    print(f"Think College: {len(programs)} programs.")
    print(f"  Left out {len(high_school or [])} only for high school students.")
    for gap in missing:
        print(f"  Not saved: {gap}")
    if len(programs) < FEWEST_EXPECTED:
        parser.error("that is too few programs. Nothing was saved.")

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    known = {college["slug"] for college in colleges}
    campuses, problems = new_campuses(
        [match for match in tc_matches if match["program_url"] in programs], known
    )
    if high_school is None:
        problems.append(
            "Think College: save every page of the search that removes programs only for "
            f"high school students: {thinkcollege.NOT_HIGH_SCHOOL_URL}"
        )
    for campus in campuses:
        print(f"New campus: {campus['name']} ({campus['city']}, {campus['state']})")
    tc = [
        source_row(slug, data, thinkcollege.SEARCH_URL, args.think_college_saved)
        for slug, data in thinkcollege.college_data(
            programs.values(), tc_matches, colleges + campuses
        ).items()
    ]
    print(f"Think College programs are at {len(tc)} colleges and campuses.")
    known_or_new = known | {campus["slug"] for campus in campuses}
    problems += (
        find_problems("CTP", ctp, known)
        + find_problems("IHEA", ihea, known)
        + find_problems("Think College", tc, known_or_new)
    )

    def guess(name: str, city: str, state: str) -> str:
        wanted = CedarCollege(url=name, name=name, city=city, state=state)
        slug = match_colleges([wanted], colleges)[0].college_slug
        return f"{name} ({city}, {state}). Best guess: {slug or 'none'}"

    for name, state in unmatched:
        city = listed[name, state]
        problems.append(f"CTP: add to ctp_matches.csv: {guess(name, city, state)}")
    for url in sorted(set(programs) - {match["program_url"] for match in tc_matches}):
        new = programs[url]
        problems.append(
            f"Think College: add to thinkcollege_matches.csv: {url} at "
            f"{guess(new.college, new.city, new.state)}"
        )
    for problem in problems:
        print(" ", problem)
    if problems:
        print(f"{len(problems)} to fix. Nothing was saved.")
        return 1
    if not args.apply:
        print("All matched. Nothing was saved: add --apply to save.")
        return 0

    if campuses:
        # Every row needs the same columns when they are added together
        columns = {column for campus in campuses for column in campus}
        supabase.table(table).insert(
            [{column: campus.get(column) for column in columns} for campus in campuses]
        ).execute()
        print(f"Added {len(campuses)} campuses to {table}.")
    for source, rows in (("ctp", ctp), ("ihea", ihea), ("thinkcollege", tc)):
        save_source(supabase, source, rows)
        if source == "thinkcollege" and missing:
            print(f"Saved {len(rows)} to {source}. Removed none: pages are missing.")
            continue
        gone = remove_others(supabase, source, {row["college_slug"] for row in rows})
        print(f"Saved {len(rows)} to {source}. Removed: {', '.join(gone) or 'none'}")
    print(f"Colleges updated by merge: {merge_sources(supabase)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
