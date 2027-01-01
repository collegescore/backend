import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.review_service import ReviewService

client = TestClient(app)
PATH = "/v0/cron/refresh-scores"


@pytest.fixture
def runs(monkeypatch):
    calls = []
    monkeypatch.setattr(
        ReviewService,
        "refresh_due_colleges",
        staticmethod(lambda: calls.append("run") or ["uw"]),
    )
    return calls


def test_vercel_can_refresh_scores(runs, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "a-long-random-secret")
    headers = {"Authorization": "Bearer a-long-random-secret"}
    response = client.get(PATH, headers=headers)
    assert response.json() == {"refreshed": ["uw"]}
    assert runs == ["run"]


@pytest.mark.parametrize("secret", [None, "", "a-long-random-secret"])
@pytest.mark.parametrize("header", [None, "", "Bearer ", "Bearer None", "Bearer no"])
def test_nobody_else_can(runs, monkeypatch, secret, header):
    if secret is None:
        monkeypatch.delenv("CRON_SECRET", raising=False)
    else:
        monkeypatch.setenv("CRON_SECRET", secret)
    headers = {} if header is None else {"Authorization": header}
    assert client.get(PATH, headers=headers).status_code == 401
    assert runs == []
