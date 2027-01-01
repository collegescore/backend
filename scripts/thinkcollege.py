"""Read Think College's directory of programs out of pages saved from a browser.

Only names, links and yes/no facts are used. Descriptions and staff contacts are not:
the site links to Think College for those.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

SEARCH_URL = "https://thinkcollege.net/college-search"
# The search with only "Remove programs that ONLY serve students in high school" ticked
NOT_HIGH_SCHOOL_URL = f"{SEARCH_URL}?fulltext=&dualenrollment%5BYes%5D=Yes"
_NOT_HIGH_SCHOOL_SEARCH = "dualenrollment =Yes"
_PROGRAM_URL = "https://thinkcollege.net/programs/"


@dataclass(frozen=True)
class Program:
    url: str  # The program's page on Think College
    name: str
    college: str
    city: str
    state: str
    website: str  # The program's own site, or ""
    housing: bool
    financial_aid: bool


def _text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _find(pattern: str, html: str) -> str:
    found = re.search(pattern, html, re.S)
    return _text(found.group(1)) if found else ""


def parse_page(html: str) -> List[Program]:
    programs = []
    for card in re.findall(
        r'(?s)<article class="node node-program-record.*?</article>', html
    ):
        name = re.search(
            r'(?s)program-search-program-name">\s*<a href="([^"]+)"[^>]*>(.*?)</a>',
            card,
        )
        if not name or not name.group(1).startswith(_PROGRAM_URL):
            raise ValueError("A program has no name or link, so the page has changed")
        website = _find(r'href="([^"]+)"[^>]*>\s*Program website', card)
        where = card[card.find("program-location") :]
        programs.append(
            Program(
                url=name.group(1),
                name=_text(name.group(2)),
                college=_find(r"field-prog-col-univ-name[^>]*>(.*?)</div>", card),
                city=_find(r'class="locality">(.*?)</span>', where),
                state=_find(r'class="administrative-area">(.*?)</span>', where),
                website=website if re.match(r"https?://", website) else "",
                housing='title="Provides housing"' in card,
                financial_aid='title="Provides financial aid access"' in card,
            )
        )
    return programs


def read_pages(
    folder: Path,
) -> Tuple[Dict[str, Program], List[str], Optional[Set[str]]]:
    """Every program in the saved pages, by link, and which results are missing.

    Programs that only take high school students are left out. Think College only says
    which they are through a search that removes them, so the last value is their links,
    or None if that search was not completely saved.
    """
    programs: Dict[str, Program] = {}
    seen: Dict[str, Set[int]] = defaultdict(set)
    totals: Dict[str, int] = {}
    not_high_school: Set[str] = set()
    for path in sorted(folder.glob("*.html")):
        html = path.read_text(encoding="utf-8", errors="replace")
        shown = re.search(r"Displaying (\d+) - (\d+) of (\d+)", html)
        address = re.search(r"saved from url=\(\d+\)(\S+)", html)
        if not shown or not address or not address.group(1).startswith(SEARCH_URL):
            continue
        first, last, total = map(int, shown.groups())
        # The same search has several spellings: "4-year+college", "4-year%20college"
        search = re.sub(r"&page=\d+|#.*", "", address.group(1))
        search = re.sub(
            r"%5B.*?%5D|\[.*?\]|\+|%20|%2F|/", " ", search.split("fulltext=")[-1]
        )
        search = " ".join(search.strip("& ").split())
        seen[search] |= set(range(first, last + 1))
        totals[search] = total
        found = {program.url: program for program in parse_page(html)}
        programs.update(found)
        if search == _NOT_HIGH_SCHOOL_SEARCH:
            not_high_school |= set(found)
    missing = [
        f"{total - len(seen[search])} of {total} results for {search}"
        for search, total in totals.items()
        if len(seen[search]) < total
    ]
    expected = totals.get(_NOT_HIGH_SCHOOL_SEARCH, 0)
    if not expected or expected > len(not_high_school):
        return programs, missing, None
    high_school = set(programs) - not_high_school
    kept = {url: programs[url] for url in programs if url in not_high_school}
    return kept, missing, high_school


def college_data(
    programs: Iterable[Program],
    matches: List[Dict[str, str]],
    known: Iterable[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """{college slug: its programs}. One program can be at several colleges.

    When a program is matched to both a campus and its main college, the main college's
    copy says which campus it is at. `known` is our colleges, with any new campuses.
    """
    campuses = {c["slug"]: c for c in known if c.get("parent_slug")}
    slugs: Dict[str, List[str]] = defaultdict(list)
    for match in matches:
        if match["slug"].strip():
            slugs[match["program_url"]].append(match["slug"].strip())
    colleges: Dict[str, Dict[str, Any]] = {}
    for program in sorted(programs, key=lambda program: program.name):
        at = dict.fromkeys(slugs[program.url])
        for slug in at:
            colleges.setdefault(slug, {"programs": []})["programs"].append(
                {
                    "name": program.name,
                    "url": program.url,
                    "website": program.website or None,
                    "housing": program.housing,
                    "financial_aid": program.financial_aid,
                    "campuses": [
                        {"slug": other, "name": campuses[other]["name"]}
                        for other in at
                        if other in campuses and campuses[other]["parent_slug"] == slug
                    ],
                }
            )
    return colleges
