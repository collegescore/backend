from fastapi.testclient import TestClient
from app.main import app
import pytest

client = TestClient(app)


def test_submit_review_unauthorized():
    # Attempting to POST without the auth token header
    response = client.post(
        "/v0/reviews",
        json={"answers": {"college_slug": "test-uni", "campus_safety": 5}},
    )

    # This proves the 'get_current_user_id' dependency is working, 
    # it wont submit a review without a auth token.
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing token"
