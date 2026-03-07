import pytest

from app.services.review_service import ReviewService
from app.schemas.review_schema import ReviewAnswers
from app.models import review_model, college_model


def test_sanitize_review_data_filters_keys():
    review = ReviewAnswers(
        answers={
            "college_slug": "state-university",
            "campus_safety": 4,
            "not_a_column": "ignore_me",
        }
    )

    payload = ReviewService._sanitize_review_data(review)

    assert "college_slug" in payload
    assert "campus_safety" in payload
    assert "not_a_column" not in payload


def test_calculate_avg_scores():
    rows = [
        {
            "campus_safety": 4,
            "peer_inclusivity": 4,
            "institution_inclusivity": 3,
            "student_language": 5,
            "staff_language": 4,
            "disability_community_access": 3,
            "accommodations_reliability": 4,
            "campus_accessibility": 5,
        },
        {
            "campus_safety": 2,
            "peer_inclusivity": 2,
            "institution_inclusivity": 3,
            "student_language": 1,
            "staff_language": 2,
            "disability_community_access": 2,
            "accommodations_reliability": 2,
            "campus_accessibility": 2,
        },
    ]

    result = ReviewService._calculate_avg_scores(rows)

    assert result["safety_overall"] == pytest.approx(3.0)
    assert result["inclusivity_overall"] == pytest.approx(3.0)
    assert result["a11y_overall"] == pytest.approx(3.0)


def test_submit_review_requires_college_slug():
    review = ReviewAnswers(answers={"campus_safety": 4})

    with pytest.raises(ValueError, match="College slug is required"):
        ReviewService.submit_review(review)


def test_submit_review_returns_success_message(monkeypatch):
    # mock result of ReviewModel.insert_review
    def fake_insert_review(self, payload):
        return {"id": "test-id"}

    # mock result of CollegeModel.get_college_by_slug
    def fake_get_college_by_slug(self, slug):
        return {"slug": slug}

    # mock result of ReviewModel.get_ratings_rows
    def fake_get_ratings_rows(self, slug):
        return [
            {
                "campus_safety": 4,
                "peer_inclusivity": 4,
                "institution_inclusivity": 3,
                "student_language": 5,
                "staff_language": 4,
                "disability_community_access": 3,
                "accommodations_reliability": 4,
                "campus_accessibility": 5,
            }
        ]

    # mock result of CollegeModel.update_college
    def fake_update_college(self, slug, data):
        return {"slug": slug, **data}

    # These are so when ReviewService call flow results in these being called the mocks are used instead
    monkeypatch.setattr(review_model.ReviewModel, "insert_review", fake_insert_review)
    monkeypatch.setattr(
        college_model.CollegeModel, "get_college_by_slug", fake_get_college_by_slug
    )
    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", fake_get_ratings_rows
    )
    monkeypatch.setattr(
        college_model.CollegeModel, "update_college", fake_update_college
    )

    review = ReviewAnswers(
        answers={
            "college_slug": "state-university",
            "campus_safety": 4,
        }
    )

    result = ReviewService.submit_review(review)

    assert result["message"] == "Review submitted successfully"
    assert result["id"] == "test-id"

    def test_get_college_reviews_found(monkeypatch):
        # mock result of ReviewModel.get_reviews_by_college
        def fake_get_reviews_by_college(self, slug):
            return [
                {
                    "college_slug": slug,
                    "created_at": "2024-01-01",
                    "share_accommodations": "Some accommodations",
                    "share_positive": "Some positive",
                    "show_positive": True,
                    "share_community_groups": "Some groups",
                    "identities": ["Lesbian", "Transgender", "Black", "Asian", "ADHD"],
                    "ratings": {
                        "a11y_overall": 4.0,
                        "safety_overall": 4.0,
                        "inclusivity_overall": 4.0,
                    },
                },
                {
                    "college_slug": slug,
                    "created_at": "2024-01-02",
                    "share_accommodations": "Some accommodations 2",
                    "share_positive": "Some positive 2",
                    "show_positive": True,
                    "share_community_groups": "Some groups 2",
                    "identities": ["Gay", "Black", "Asian", "ADHD"],
                    "ratings": {
                        "a11y_overall": 3.0,
                        "safety_overall": 4.0,
                        "inclusivity_overall": 3.5,
                    },
                },
            ]

        monkeypatch.setattr(
            ReviewService, "get_reviews_by_college", fake_get_reviews_by_college
        )
        result = ReviewService.get_reviews_by_college("state-university")
        assert result is not None
