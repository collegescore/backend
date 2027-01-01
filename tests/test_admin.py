from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.admin_model import AdminModel
from app.models.college_model import CollegeModel
from app.models.review_model import ReviewModel
from app.services.review_service import ReviewService
from app.utils.auth import get_current_user_id

client = TestClient(app)
ADMIN = str(uuid4())
REVIEW = str(uuid4())
ROW = {
    "id": REVIEW,
    "user_id": "writer",
    "college_slug": "example",
    "created_at": "2026-12-31T00:00:00+00:00",
    "experience_text": " Ramps are good. ",
    "show_experience": False,
    "race_ethnicity_text": "One",
    "lgbtq_identity": "Two",
    "show_identity_text": True,
    "share_positive": "",
}


@pytest.fixture
def sign_in(monkeypatch):
    monkeypatch.setattr(AdminModel, "is_admin", lambda self, user: user == ADMIN)

    def as_user(user_id):
        app.dependency_overrides[get_current_user_id] = lambda: user_id

    yield as_user
    app.dependency_overrides.clear()


def test_only_administrators_get_in(sign_in):
    requests = [("GET", "/v0/admin/reviews"), ("POST", f"/v0/admin/reviews/{REVIEW}")]
    for method, path in requests:
        assert client.request(method, path, json={"show": []}).status_code == 401
    sign_in("someone-else")
    for method, path in requests:
        assert client.request(method, path, json={"show": []}).status_code == 403


def test_lists_written_answers_without_who_wrote_them(sign_in, monkeypatch):
    asked = []

    def rows(self, columns, decided):
        asked.append(decided)
        return [ROW, {"id": "2", "college_slug": "no-text"}]

    monkeypatch.setattr(ReviewModel, "get_reviews_with_text", rows)
    sign_in(ADMIN)
    response = client.get("/v0/admin/reviews")
    [review] = response.json()
    assert asked == [False]
    assert review["answers"] == [
        {"answer": "experience", "texts": ["Ramps are good."], "shown": False},
        {"answer": "identity", "texts": ["One", "Two"], "shown": True},
    ]
    assert "writer" not in response.text


def test_shows_only_the_approved_answers(sign_in, monkeypatch):
    saved = {}
    queued = []
    monkeypatch.setattr(
        ReviewService,
        "record_college_review_change",
        lambda slug, force=False: queued.append(slug) or False,
    )

    def update(self, review_id, changes):
        saved.update(changes, id=review_id)
        return ROW

    monkeypatch.setattr(ReviewModel, "update_review", update)
    sign_in(ADMIN)
    url = f"/v0/admin/reviews/{REVIEW}"
    assert client.post(url, json={"show": ["user_id"]}).status_code == 422
    assert saved == {}
    assert client.post(url, json={"show": ["experience"]}).status_code == 204
    shown = {k for k, v in saved.items() if k.startswith("show_") and v}
    hidden = {k for k, v in saved.items() if k.startswith("show_") and not v}
    assert shown == {"show_experience"} and len(hidden) == 5
    assert saved["id"] == REVIEW and saved["moderated_by"] == ADMIN
    assert saved["reviewed_by_mod"] is True and saved["rejected"] is False
    assert queued == []
    # Publishing nothing rejects the whole review and queues a batched refresh
    assert client.post(url, json={"show": []}).status_code == 204
    assert saved["rejected"] is True
    assert queued == ["example"]


def test_a_missing_review_is_not_found(sign_in, monkeypatch):
    def update(self, review_id, changes):
        raise ValueError("Review not found")

    monkeypatch.setattr(ReviewModel, "update_review", update)
    sign_in(ADMIN)
    response = client.post(f"/v0/admin/reviews/{REVIEW}", json={"show": []})
    assert response.status_code == 404


def test_records_why_answers_are_hidden(sign_in, monkeypatch):
    saved = []
    monkeypatch.setattr(
        ReviewModel,
        "update_review",
        lambda self, review_id, changes: saved.append(changes) or ROW,
    )
    monkeypatch.setattr(
        ReviewService,
        "record_college_review_change",
        lambda slug, force=False: False,
    )
    sign_in(ADMIN)

    def decide(**decision):
        url = f"/v0/admin/reviews/{REVIEW}"
        return client.post(url, json={"show": [], **decision}).status_code

    assert decide(reason="test", note="ignored") == 204
    assert decide(reason="other", note=" Names a student ") == 204
    assert decide(reason="other", note=" ") == 422
    assert decide(reason="boring") == 422
    # Publishing everything later clears an old reason
    assert decide() == 204
    assert [(c["hidden_reason"], c["hidden_note"]) for c in saved] == [
        ("test", None),
        ("other", "Names a student"),
        (None, None),
    ]


def test_scores_are_cleared_when_every_review_is_rejected(monkeypatch):
    def no_rows(self, slug, created_before=None):
        raise ValueError("No ratings found for this college")

    saved = {}
    monkeypatch.setattr(
        CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {"slug": slug, "pending_review_updates": 2},
    )
    monkeypatch.setattr(ReviewModel, "get_ratings_rows", no_rows)
    monkeypatch.setattr(
        CollegeModel,
        "apply_score_refresh",
        lambda self, slug, data, consumed_pending: saved.update(
            {**data, "consumed_pending": consumed_pending}
        ),
    )
    ReviewService.refresh_college_scores("example")
    assert saved["num_reviews"] == 0
    assert saved["safety_overall"] is None
    assert saved["inclusivity_overall"] is None
    assert saved["a11y_overall"] is None
    assert saved["category_rating_averages"] is None
    assert saved["identity_summary"] is None
    assert saved["consumed_pending"] == 2
    assert isinstance(saved["last_aggregated_at"], str)
