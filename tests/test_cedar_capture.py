import sys
from urllib.robotparser import RobotFileParser

import pytest

from scripts.cedar import capture as cedar

LIST = f"{cedar.SITE}{cedar.LIST_PATH}?f%5B0%5D=state%3AWA"


class FakePage:
    """A browser page. Each URL maps to a list of (status, title) visits."""

    def __init__(self, visits, links=None):
        self.visits = visits
        self.links = links or {}
        self.loaded = []
        self.waits = 0
        self.person_present = True

    def goto(self, url, wait_until):
        self.loaded.append(url)
        self.url = url
        outcomes = self.visits.get(url, [(200, "College")])
        self.status, self.page_title = (
            outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        )
        return self

    def title(self):
        return self.page_title

    def content(self):
        return "".join(f'<a href="{h}">x</a>' for h in self.links.get(self.url, []))

    def wait_for_timeout(self, _ms):
        self.waits += 1
        if (
            self.person_present
            and getattr(self, "page_title", "") == "Just a moment..."
        ):
            self.page_title = "College"

    def locator(self, _selector):
        return self

    def count(self):
        return 0


def make_visitor(page):
    robots = RobotFileParser()
    robots.parse(["User-agent: *", "Disallow: /search/"])
    return cedar.Visitor(page, robots, delay=0)


def url_for(slug):
    return f"{cedar.SITE}/institution/{slug}"


def test_waits_for_a_person_and_never_saves_the_check_page(tmp_path):
    page = FakePage({url_for("a"): [(403, "Just a moment..."), (200, "College")]})
    counts = cedar.capture(
        make_visitor(page), [url_for("a")], cedar.Archive(tmp_path), None
    )
    assert counts["saved"] == 1
    assert page.loaded == [url_for("a"), url_for("a")]


def test_stops_when_nobody_completes_the_check(tmp_path, monkeypatch):
    monkeypatch.setattr(cedar, "CHECK_TIMEOUT_SECONDS", 0.01)
    page = FakePage({url_for("a"): [(403, "Just a moment...")]})
    page.person_present = False
    with pytest.raises(cedar.SiteRefused):
        cedar.capture(make_visitor(page), [url_for("a")], cedar.Archive(tmp_path), None)
    assert not list((tmp_path / "pages").iterdir())


def test_stops_after_repeated_refusals(tmp_path):
    urls = [url_for(str(i)) for i in range(10)]
    page = FakePage({u: [(429, "Too many requests")] for u in urls})
    with pytest.raises(cedar.SiteRefused):
        cedar.capture(make_visitor(page), urls, cedar.Archive(tmp_path), None)
    assert len(page.loaded) == cedar.MAX_REFUSALS_IN_A_ROW


def test_resumes_without_reloading_finished_pages(tmp_path):
    urls = [url_for("a"), url_for("gone"), url_for("b")]
    visits = {url_for("gone"): [(404, "Not found")]}
    first = cedar.capture(
        make_visitor(FakePage(visits)), urls, cedar.Archive(tmp_path), 2
    )
    assert first == {"saved": 1, "missing": 1, "error": 0}
    page = FakePage({})
    cedar.capture(make_visitor(page), urls, cedar.Archive(tmp_path), None)
    assert page.loaded == [url_for("b")]


def test_saves_every_list_page_once_and_resumes(tmp_path):
    second = f"{LIST}&amp;page=1"
    links = {
        LIST: ["/institution/a#top", "/about", second, "https://x.org/institution/z"],
        f"{LIST}&page=1": ["/index.php/institution/b?x=1", second, "/other?page=2"],
    }
    page = FakePage({}, links)
    archive = cedar.Archive(tmp_path)
    found = cedar.save_lists(make_visitor(page), [LIST], archive)
    assert found == [url_for("a"), url_for("b")]
    assert page.loaded == [LIST, f"{LIST}&page=1"]

    # A second run reads the saved lists instead of visiting the site again
    page = FakePage({}, links)
    again = cedar.save_lists(make_visitor(page), [LIST], cedar.Archive(tmp_path))
    assert again == found
    assert page.loaded == []


def test_respects_robots_txt():
    page = FakePage({})
    with pytest.raises(PermissionError):
        make_visitor(page).load(f"{cedar.SITE}/search/colleges")
    assert page.loaded == []


def test_requires_written_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(cedar, "load_robots", lambda: pytest.fail("contacted CeDaR"))
    missing = str(tmp_path / "none.eml")
    monkeypatch.setattr(sys, "argv", ["capture", "detailed", "--permission", missing])
    with pytest.raises(SystemExit):
        cedar.main()
