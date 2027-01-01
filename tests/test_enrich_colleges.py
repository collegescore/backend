import sys

import pytest
import requests

from scripts.crosswalk import enrich_colleges, sources
from scripts.crosswalk.sources import CensusDemographics, GeoIdentifiers


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeTable:
    """Minimal stand-in for a Supabase table that records updates."""

    def __init__(self, rows):
        self.rows = rows
        self.updates = {}
        self.sources = {}
        self.merges = 0

    def table(self, name):
        self.name = name
        return self

    def upsert(self, rows):
        self.sources[self.name] = rows
        return self

    def rpc(self, _name, _args):
        self.merges += 1
        self.data = 1
        return self

    def select(self, *_args):
        return self

    def order(self, _column):
        return self

    def range(self, start, stop):
        self.data = self.rows[start : stop + 1]
        return self

    def update(self, values):
        self.pending = values
        return self

    def eq(self, _column, slug):
        self.updates[slug] = self.pending
        return self

    def execute(self):
        return self


SCHOOL = {
    "ipeds_unitid": "1",
    "opeid": "00100200",
    "name": "Example College",
    "state": "WA",
    "lat": 47.6,
    "lon": -122.3,
    "university_summary": {"total_enrollment": 500, "undergrad_enrollment": None},
}
SEATTLE = GeoIdentifiers("53", "53033", place_fips="63000")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(sources.time, "sleep", lambda _seconds: None)


@pytest.mark.parametrize("failure", ["status", "exception"])
def test_errors_never_contain_the_api_key(monkeypatch, failure):
    def fake_get(url, params, timeout):
        if failure == "exception":
            raise requests.ConnectionError(f"{url}?api_key={params['api_key']}")
        return FakeResponse(status_code=403)

    monkeypatch.setattr(sources.requests, "get", fake_get)
    with pytest.raises(RuntimeError) as excinfo:
        sources.fetch_scorecard_schools_by_id(["1"], api_key="my-secret")
    assert "my-secret" not in str(excinfo.value)


def test_temporary_failures_are_retried(monkeypatch):
    responses = [FakeResponse(status_code=429), FakeResponse({"ok": True})]
    monkeypatch.setattr(sources.requests, "get", lambda *a, **k: responses.pop(0))
    assert sources._get_json("https://example.com/x", {}) == {"ok": True}


def test_scorecard_ids_are_requested_in_batches(monkeypatch):
    batches = []

    def fake_get(_url, params, timeout):
        ids = params["id"].split(",")
        batches.append(len(ids))
        return FakeResponse({"results": [{"id": int(i)} for i in ids]})

    monkeypatch.setattr(sources.requests, "get", fake_get)
    schools = sources.fetch_scorecard_schools_by_id(
        [str(i) for i in range(1, 251)], api_key="k"
    )
    assert batches == [100, 100, 50]
    assert len(schools) == 250


def test_census_reuses_state_tables_and_falls_back_to_county(monkeypatch):
    calls = []

    def fake_get(_url, params, timeout):
        calls.append(params["for"])
        code = "63000" if params["for"] == "place:*" else "033"
        row = [params["for"], "100", "60", "10", "10", "5", "1", "1", "3", "10"]
        return FakeResponse([["header"], [*row, "53", code]])

    monkeypatch.setattr(sources.requests, "get", fake_get)
    census = CensusDemographics(api_key="k")
    for _ in range(3):
        assert census.lookup(SEATTLE)["geographic_scope"] == "place"
    unincorporated = GeoIdentifiers("53", "53033")
    assert census.lookup(unincorporated)["geographic_scope"] == "county"
    assert calls == ["place:*", "county:*"]


def test_load_colleges_reads_past_the_row_limit():
    table = FakeTable([{"slug": str(i)} for i in range(2500)])
    assert len(enrich_colleges.load_colleges(table, "colleges")) == 2500


def test_update_keeps_details_that_scorecard_does_not_provide(monkeypatch):
    monkeypatch.setattr(enrich_colleges, "geocode_coordinates", lambda *_: SEATTLE)
    monkeypatch.setattr(CensusDemographics, "lookup", lambda *_: {"white": 1})
    row = {
        "slug": "a",
        "university_summary": {"degrees_awarded": ["BA"], "undergrad_enrollment": 9},
        "accessibility_info": {"dso_phone": "1", "city_overview": {"transit": 2}},
    }
    columns, data = enrich_colleges.build_update(row, SCHOOL, CensusDemographics("k"))
    assert data["scorecard"] == {
        "degrees_awarded": ["BA"],
        "undergrad_enrollment": 9,
        "total_enrollment": 500,
    }
    # Only Census data: the merge keeps everything else in accessibility_info
    assert data["census"] == {"white": 1}
    assert "accessibility_info" not in columns
    # The geocoder found no metro area, so any existing value is left alone
    assert "cbsa_code" not in columns


@pytest.mark.parametrize("apply", [True, False])
def test_enrich_saves_only_matching_schools_when_applying(monkeypatch, apply):
    monkeypatch.setenv("USE_TEST_TABLES", "true")
    rows = [
        {"slug": "good", "id": 1, "state": "WA"},
        {"slug": "other-state", "id": 1, "state": "OR"},
        {"slug": "unknown", "id": 2, "state": "WA"},
    ]
    monkeypatch.setattr(
        enrich_colleges, "fetch_scorecard_schools_by_id", lambda _ids: {"1": SCHOOL}
    )
    monkeypatch.setattr(enrich_colleges, "geocode_coordinates", lambda *_: None)
    table = FakeTable(rows)
    counts = enrich_colleges.enrich(table, "test_colleges", rows, apply)
    assert counts == {"OK" if apply else "DRY": 1, "REVIEW": 1, "SKIP": 1}
    assert list(table.updates) == (["good"] if apply else [])
    assert list(table.sources) == (["test_college_scorecard"] if apply else [])
    assert table.merges == (1 if apply else 0)


def test_real_table_requires_confirmation(monkeypatch):
    monkeypatch.setenv("USE_TEST_TABLES", "false")
    monkeypatch.setattr(sys, "argv", ["enrich_colleges", "--apply"])
    monkeypatch.setattr(
        enrich_colleges, "get_supabase", lambda: pytest.fail("connected to Supabase")
    )
    with pytest.raises(SystemExit):
        enrich_colleges.main()
