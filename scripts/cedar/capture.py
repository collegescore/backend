"""
Save CeDaR (cedardatabase.org) college pages, WITH THE OWNERS' WRITTEN PERMISSION.

CeDaR checks that visitors are human. This script does not try to defeat that. It
opens a normal, visible browser window, and whenever the check appears it stops
and waits for a person to complete it. It also follows the site's robots.txt,
loads one page at a time, and stops if the site starts refusing requests.

It saves whole pages, so the data can be extracted later even if the site goes
offline. Pages already saved are skipped: run the same command again to continue.

Setup (once):
    pip install playwright && playwright install chromium

Usage:
    # Colleges that gave detailed answers: saves the lists and each college's page
    python -m scripts.cedar.capture detailed --permission ~/cedar-approval.eml --limit 5
    # Contact details for every college, which are on the list pages themselves
    python -m scripts.cedar.capture contacts --permission ~/cedar-approval.eml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

SITE = "https://www.cedardatabase.org"
COLLEGE_PATH = "/institution/"
LIST_PATH = "/solr-search/content"
# CeDaR's own search filters
LISTS = {
    "detailed": [
        f"{SITE}{LIST_PATH}?f%5B0%5D=institution_provided_disability_information%3A1"
    ],
    # 4-year, 2-year, and other
    "contacts": [
        f"{SITE}{LIST_PATH}?f%5B0%5D=degree_type%3A{kind}" for kind in (4, 2, 3)
    ],
}
MIN_DELAY_SECONDS = 2.0
CHECK_TIMEOUT_SECONDS = 15 * 60
MAX_REFUSALS_IN_A_ROW = 3


class SiteRefused(Exception):
    """The site is refusing requests, so the run should stop."""


class _LinkFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.hrefs.append(href)


def find_hrefs(html: str) -> List[str]:
    finder = _LinkFinder()
    finder.feed(html)
    return finder.hrefs


def college_links(page_url: str, hrefs: List[str]) -> List[str]:
    """College pages on the same site that are linked from this page."""
    links = (
        # Some links go through index.php, which leads to the same page
        urldefrag(urljoin(page_url, href)).url.replace("/index.php/", "/", 1)
        for href in hrefs
    )
    return [
        link.split("?")[0]
        for link in links
        if urlsplit(link).netloc == urlsplit(page_url).netloc
        and urlsplit(link).path.startswith(COLLEGE_PATH)
    ]


def next_list_pages(page_url: str, hrefs: List[str]) -> List[str]:
    """Other pages of the same list (same path, with a page number)."""
    here = urlsplit(page_url)
    links = (urldefrag(urljoin(page_url, href)).url for href in hrefs)
    return [
        link
        for link in links
        if (urlsplit(link).netloc, urlsplit(link).path) == (here.netloc, here.path)
        and re.search(r"(^|&)page=", urlsplit(link).query)
    ]


class Archive:
    """Saved pages, plus a log of what was fetched and when."""

    def __init__(self, folder: Path):
        self.pages = folder / "pages"
        self.pages.mkdir(parents=True, exist_ok=True)
        self.log_path = folder / "log.jsonl"
        self.finished: Dict[str, Optional[str]] = {}
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                if entry["status"] in ("saved", "missing"):
                    self.finished[entry["url"]] = entry.get("file")

    def record(self, url: str, status: str, html: Optional[str] = None) -> None:
        entry = {
            "url": url,
            "status": status,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if html is not None:
            name = re.sub(r"[^a-z0-9-]+", "_", urlsplit(url).path.split("/")[-1])[:80]
            digest = hashlib.sha256(url.encode()).hexdigest()[:8]
            path = self.pages / f"{name}-{digest}.html"
            path.write_text(html, encoding="utf-8")
            entry["file"] = path.name
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")
        if status in ("saved", "missing"):
            self.finished[url] = entry.get("file")

    def read(self, url: str) -> Optional[str]:
        """A page saved earlier, or None."""
        name = self.finished.get(url)
        return (self.pages / name).read_text(encoding="utf-8") if name else None


class Visitor:
    """Loads pages politely, handing any human check to the person watching."""

    def __init__(self, page: Any, robots: RobotFileParser, delay: float):
        self.page = page
        self.robots = robots
        self.delay = delay
        self.refusals = 0

    def _human_check_showing(self) -> bool:
        return (
            self.page.title().strip().lower().startswith("just a moment")
            or self.page.locator("#challenge-error-text").count() > 0
        )

    def _wait_for_person(self) -> None:
        print(
            "\a\n>>> CeDaR is asking whether you are human. Please complete the "
            "check in the browser window. Waiting...",
            flush=True,
        )
        deadline = time.monotonic() + CHECK_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self.page.wait_for_timeout(2000)
            if not self._human_check_showing():
                print(">>> Thank you, continuing.", flush=True)
                return
        raise SiteRefused("the human check was not completed")

    def load(self, url: str) -> Optional[str]:
        """Return the page's HTML, or None if there is no such page."""
        if not self.robots.can_fetch("*", url):
            raise PermissionError(f"robots.txt does not allow {url}")

        self.page.wait_for_timeout(self.delay * 1000)
        response = self.page.goto(url, wait_until="domcontentloaded")
        if self._human_check_showing():
            self._wait_for_person()
            self.page.wait_for_timeout(self.delay * 1000)
            response = self.page.goto(url, wait_until="domcontentloaded")
            if self._human_check_showing():
                raise SiteRefused("the human check came straight back")

        status = response.status if response else 0
        if status in (404, 410):
            self.refusals = 0
            return None
        if status != 200:
            self.refusals += 1
            if self.refusals >= MAX_REFUSALS_IN_A_ROW:
                raise SiteRefused(f"HTTP {status}, {self.refusals} times in a row")
            raise RuntimeError(f"HTTP {status}")
        self.refusals = 0
        return str(self.page.content())


def save_lists(visitor: Visitor, starts: List[str], archive: Archive) -> List[str]:
    """Save list pages and the pages that follow them. Returns the colleges listed."""
    queue, seen = list(starts), set(starts)
    colleges: Dict[str, None] = {}
    while queue:
        url = queue.pop(0)
        html = archive.read(url)
        if html is None:
            html = visitor.load(url)
            archive.record(url, "missing" if html is None else "saved", html)
            print(f"  list {len(seen) - len(queue)} of {len(seen)}+: {url}", flush=True)
        if html is None:
            continue
        hrefs = find_hrefs(html)
        colleges.update(dict.fromkeys(college_links(url, hrefs)))
        for link in next_list_pages(url, hrefs):
            if link not in seen:
                seen.add(link)
                queue.append(link)
    return list(colleges)


def capture(
    visitor: Visitor, urls: List[str], archive: Archive, limit: Optional[int]
) -> Dict[str, int]:
    """Save each college page that has not been saved already."""
    todo = [u for u in dict.fromkeys(urls) if u not in archive.finished][:limit]
    counts = {"saved": 0, "missing": 0, "error": 0}
    print(f"{len(todo)} pages to save.", flush=True)
    for number, url in enumerate(todo, start=1):
        try:
            html = visitor.load(url)
        except SiteRefused:
            raise
        except Exception as exc:
            status, html = "error", None
            print(f"  {url}: {exc}")
        else:
            status = "missing" if html is None else "saved"
        archive.record(url, status, html)
        counts[status] += 1
        print(f"  [{number}/{len(todo)}] {status} {url}", flush=True)
    return counts


def load_robots() -> RobotFileParser:
    response = requests.get(f"{SITE}/robots.txt", timeout=30)
    response.raise_for_status()
    robots = RobotFileParser()
    robots.parse(response.text.splitlines())
    return robots


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Save CeDaR college pages, with the owners' written permission."
    )
    parser.add_argument("what", choices=sorted(LISTS), help="Which data to save.")
    parser.add_argument(
        "--permission",
        type=Path,
        required=True,
        help="Saved copy of the email in which CeDaR's owners approve this.",
    )
    parser.add_argument(
        "--limit", type=int, help="Save at most this many college pages."
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help=f"Seconds between pages (default 3, minimum {MIN_DELAY_SECONDS:g}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path.home() / "cedar-capture",
        help="Folder for saved pages (default ~/cedar-capture). Keep it out of git.",
    )
    args = parser.parse_args()

    permission = args.permission.expanduser()
    if not permission.is_file() or permission.stat().st_size == 0:
        parser.error(f"no approval found at {permission}. Get written approval first.")
    if args.delay < MIN_DELAY_SECONDS:
        parser.error(f"--delay must be at least {MIN_DELAY_SECONDS:g} seconds")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        parser.error("run: pip install playwright && playwright install chromium")

    output = args.output.expanduser()
    archive = Archive(output)
    robots = load_robots()
    print(f"Saving to {output}. {len(archive.finished)} pages already done.")

    with sync_playwright() as playwright:
        # A saved profile keeps the completed human check between runs
        browser = playwright.chromium.launch_persistent_context(
            str(output / "browser-profile"), headless=False
        )
        try:
            visitor = Visitor(browser.new_page(), robots, args.delay)
            colleges = save_lists(visitor, LISTS[args.what], archive)
            print(f"{len(colleges)} colleges listed.")
            if args.what == "detailed":
                counts = capture(visitor, colleges, archive, args.limit)
                print("Finished:", ", ".join(f"{k} {v}" for k, v in counts.items()))
        except SiteRefused as exc:
            print(f"\nStopped: {exc}. Saved pages are kept. Check with CeDaR's owners.")
            return 1
        finally:
            browser.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
