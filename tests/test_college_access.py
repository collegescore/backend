from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.admin_model import AdminModel
from app.models.college_access_model import CollegeAccessModel
from app.models.college_model import CollegeModel
from app.utils.auth import get_current_claims

client = TestClient(app)
ADMIN, STAFF = str(uuid4()), str(uuid4())


class FakeModel:
    """Keeps requests and updates in memory"""

    def __init__(self):
        self.requests = {}
        self.updates = []

    def get_status(self, user_id, slug):
        request = self.requests.get((user_id, slug))
        return request["status"] if request else None

    def add_request(self, request):
        key = (request["user_id"], request["college_slug"])
        self.requests.setdefault(key, {**request, "status": "pending"})

    def decide(self, request_id, decision):
        self.requests[(STAFF, "mine")].update(decision)

    def get_updates(self, slug=None, limit=100):
        rows = [u for u in reversed(self.updates) if slug in (None, u["college_slug"])]
        return rows[:limit]

    def get_update_slug(self, update_id):
        found = [u["college_slug"] for u in self.updates if u["id"] == update_id]
        return found[0] if found else None

    def add_update(self, slug, data, user_id):
        row = {"id": len(self.updates) + 1, "college_slug": slug, "data": data}
        self.updates.append({**row, "created_at": "2027-01-01", "by": user_id})


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    for name in vars(FakeModel):
        if not name.startswith("_"):
            method = getattr(fake, name)
            monkeypatch.setattr(
                CollegeAccessModel, name, lambda self, *a, _m=method, **k: _m(*a, **k)
            )
    monkeypatch.setattr(AdminModel, "is_admin", lambda self, user: user == ADMIN)
    monkeypatch.setattr(CollegeModel, "get_college_by_slug", lambda self, slug: {})
    yield fake
    app.dependency_overrides.clear()


def sign_in(user_id):
    claims = {"sub": user_id, "email": "staff@example.edu"}
    app.dependency_overrides[get_current_claims] = lambda: claims


def approve():
    sign_in(ADMIN)
    url = f"/v0/admin/college-access/{uuid4()}"
    assert client.post(url, json={"approve": True}).status_code == 204
    sign_in(STAFF)


def test_everything_needs_someone_signed_in(model):
    for method, path in [
        ("GET", "/v0/colleges/mine/access"),
        ("POST", "/v0/colleges/mine/access"),
        ("POST", "/v0/colleges/mine/updates"),
        ("GET", "/v0/admin/college-access"),
        ("GET", "/v0/admin/college-updates"),
    ]:
        response = client.request(method, path, json={"role": "Director"})
        assert response.status_code == 401, path


def test_staff_can_update_only_their_own_college_once_approved(model):
    sign_in(STAFF)
    url = "/v0/colleges/mine"
    assert client.get(f"{url}/access").json() == {"status": "none"}
    response = client.post(
        f"{url}/access", json={"role": "Director", "email": "fake@example.edu"}
    )
    assert response.json() == {"status": "pending"}
    assert model.requests[(STAFF, "mine")]["email"] == "staff@example.edu"
    assert client.post(f"{url}/updates", json={}).status_code == 403
    assert client.get("/v0/admin/college-access").status_code == 403

    approve()
    details = {"dso_phone": " 555-0100 ", "dso_email": "", "has_asl_program": False}
    assert client.post(f"{url}/updates", json=details).status_code == 204
    other = client.post("/v0/colleges/other/updates", json=details)
    assert other.status_code == 403
    [update] = model.updates
    assert update["data"]["dso_phone"] == "555-0100"
    # Cleared details are kept as null, which hides older values
    assert update["data"]["dso_email"] is None
    assert len(update["data"]) == 11


@pytest.mark.parametrize(
    "details",
    [
        {"dso_url": "javascript:alert(1)"},
        {"dso_email": "not an email"},
        {"accommodations_provided": ["x"] * 61},
        {"a11y_overall": 5},
    ],
)
def test_unsafe_details_are_refused(model, details):
    model.requests[(STAFF, "mine")] = {"status": "approved"}
    sign_in(STAFF)
    response = client.post("/v0/colleges/mine/updates", json=details)
    assert response.status_code == 422 and model.updates == []


def test_an_administrator_can_undo_the_latest_update(model):
    model.add_update("mine", {"dso_phone": "1"}, STAFF)
    model.add_update("mine", {"dso_phone": "2"}, STAFF)
    model.add_update("other", {"dso_phone": "3"}, STAFF)
    sign_in(ADMIN)
    url = "/v0/admin/college-updates"
    assert [u["is_latest"] for u in client.get(url).json()] == [True, True, False]
    assert client.post(f"{url}/1/undo").status_code == 409
    assert client.post(f"{url}/2/undo").status_code == 204
    assert client.post(f"{url}/3/undo").status_code == 204
    # Undoing adds rows, and never changes earlier ones
    assert [u["data"] for u in model.updates[3:]] == [{"dso_phone": "1"}, {}]
    assert len(model.updates) == 5
