import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.college_model import CollegeModel
from app.models.saved_college_model import SavedCollegeModel
from app.routes import saved_colleges
from app.utils.auth import get_current_user_id

client = TestClient(app)
URL = "/v0/me/saved-colleges"


@pytest.fixture
def saved(monkeypatch):
    """{user: saved slugs}, kept in memory. Colleges a to d exist."""
    lists: dict = {}
    monkeypatch.setattr(
        SavedCollegeModel, "get_slugs", lambda self, user: lists.get(user, [])[::-1]
    )
    monkeypatch.setattr(
        SavedCollegeModel,
        "add",
        lambda self, user, slug: lists.setdefault(user, []).append(slug),
    )
    monkeypatch.setattr(
        SavedCollegeModel,
        "remove",
        lambda self, user, slug: slug in lists.get(user, [])
        and lists[user].remove(slug),
    )
    monkeypatch.setattr(
        CollegeModel,
        "get_colleges_by_slugs",
        lambda self, slugs: [
            {"slug": slug, "name": slug.upper(), "ratings": {"private": 1}}
            for slug in "abcd"
            if slug in slugs
        ],
    )
    yield lists
    app.dependency_overrides.clear()


def sign_in(user):
    app.dependency_overrides[get_current_user_id] = lambda: user


def test_needs_sign_in(saved, monkeypatch):
    monkeypatch.setattr("app.utils.auth.JWKS_URL", "https://example.com/keys")
    for response in (
        client.get(URL),
        client.put(f"{URL}/a"),
        client.delete(f"{URL}/a"),
    ):
        assert response.status_code == 401


def test_people_only_see_and_change_their_own_list(saved):
    sign_in("one")
    for slug in ("a", "b", "b"):
        assert client.put(f"{URL}/{slug}").status_code == 204
    assert client.get(URL).json() == [
        {"slug": "b", "name": "B", "city": None, "state": None},
        {"slug": "a", "name": "A", "city": None, "state": None},
    ]
    sign_in("two")
    assert client.get(URL).json() == []
    assert client.delete(f"{URL}/a").status_code == 204
    assert saved["one"] == ["a", "b"]
    sign_in("one")
    client.delete(f"{URL}/a")
    assert saved["one"] == ["b"]


def test_unknown_colleges_and_full_lists(saved, monkeypatch):
    sign_in("one")
    assert client.put(f"{URL}/nope").status_code == 404
    monkeypatch.setattr(saved_colleges, "MAX_SAVED", 1)
    assert client.put(f"{URL}/a").status_code == 204
    assert client.put(f"{URL}/b").status_code == 409
    assert client.put(f"{URL}/a").status_code == 204
