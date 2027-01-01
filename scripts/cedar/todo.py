"""
Write pages of links to the CeDaR pages that still need saving by hand:
cedar-to-save.html (colleges) and cedar-lists-to-save.html (list pages). Neither has
any other links, so a browser tool can open every link on them.

Covers 2- and 4-year colleges that gave CeDaR detailed answers. A college can only be
linked once the list page that names it is saved, so save the list pages first and run
this again. It makes no web requests.

Example:
    python3 -m scripts.cedar.todo ../cedar
"""

from __future__ import annotations

import argparse
import re
import sys
from html import escape
from itertools import groupby
from pathlib import Path
from typing import Dict, List, Set, Tuple

from scripts.cedar.pages import CedarCollege, parse_page

LIST_URL = (
    "https://www.cedardatabase.org/solr-search/content?f%5B0%5D=degree_type%3A2"
    "&f%5B1%5D=degree_type%3A4"
    "&f%5B2%5D=institution_provided_disability_information%3A1&page="
)
PER_PAGE = 25
_RANGE = re.compile(r"(\d+)\s*-\s*\d+\s+of\s+([\d,]+)")


def _link(url: str, text: str) -> str:
    return f'<li><a href="{escape(url)}">{escape(text)}</a></li>'


def _page(title: str, body: List[str]) -> str:
    return "\n".join(
        [
            '<!doctype html><html lang="en"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width">',
            f"<title>{title}</title></head><body><main><h1>{title}</h1>",
            *body,
            "</main></body></html>\n",
        ]
    )


def build_pages(folder: Path) -> Tuple[str, str]:
    """The page of missing colleges, and the page of missing lists."""
    listed: Dict[str, CedarCollege] = {}
    saved: Set[str] = set()
    detailed: Set[str] = set()
    saved_lists: Set[int] = set()
    total = 0
    for path in sorted(folder.glob("*.htm*")):
        html = path.read_text(encoding="utf-8", errors="replace")
        colleges = parse_page(html)
        source = re.search(r"saved from url=\(\d+\)(\S+)", html)
        if source and "/solr-search/" in source.group(1):
            if "institution_provided_disability_information" not in source.group(1):
                continue
            shown = _RANGE.search(re.sub(r"<[^>]+>", " ", html))
            if shown:
                saved_lists.add((int(shown.group(1)) - 1) // PER_PAGE)
                total = int(shown.group(2).replace(",", ""))
            listed.update((college.url, college) for college in colleges)
        elif len(colleges) == 1:
            saved.add(colleges[0].url)
            if colleges[0].has_details:
                detailed.add(colleges[0].url)

    lists: List[int] = [n for n in range(-(-total // PER_PAGE)) if n not in saved_lists]
    missing = sorted(
        (c for url, c in listed.items() if url not in saved),
        key=lambda c: (c.state, c.name),
    )
    unnamed = max(0, total - len(listed.keys() | detailed))
    print(
        f"{len(missing)} colleges and {len(lists)} list pages to save. About {unnamed} "
        "more colleges will appear after the list pages are saved."
    )
    college_parts: List[str] = []
    for state, group in groupby(missing, key=lambda c: c.state):
        links = [_link(c.url, c.name) for c in group]
        college_parts += [f"<h2>{escape(state)}</h2><ul>", *links, "</ul>"]
    list_links = [
        _link(
            f"{LIST_URL}{n}",
            f"Colleges {n * PER_PAGE + 1} to {min(total, (n + 1) * PER_PAGE)}",
        )
        for n in lists
    ]
    return (
        _page("CeDaR colleges still to save", college_parts),
        _page("CeDaR list pages still to save", ["<ul>", *list_links, "</ul>"]),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="List CeDaR pages still to save.")
    parser.add_argument("folder", type=Path, help="Folder of saved pages.")
    folder = parser.parse_args().folder
    if not folder.is_dir():
        parser.error(f"{folder} is not a folder")
    names = ("cedar-to-save.html", "cedar-lists-to-save.html")
    for name, page in zip(names, build_pages(folder)):
        output = folder.resolve().parent / name
        output.write_text(page, encoding="utf-8")
        print(f"Open {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
