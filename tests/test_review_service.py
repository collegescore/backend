import pytest

from app.services.review_service import ReviewService
from app.schemas.review_schema import ReviewAnswers, ReviewRequest
from app.models import review_model, college_model

# A constant to use across tests
TEST_USER_ID = "user-123-abc"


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
        ReviewService.submit_review(review, TEST_USER_ID)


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

    # mock result of ReviewModel.get_num_reviews
    def fake_get_num_reviews(self, slug):
        return 1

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
        review_model.ReviewModel, "get_num_reviews", fake_get_num_reviews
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

    result = ReviewService.submit_review(review, TEST_USER_ID)

    assert result["message"] == "Review submitted successfully"
    assert result["id"] == "test-id"


def test_submit_review_injects_user_id(monkeypatch):
    captured_payload = {}

    def fake_insert_review(self, payload):
        nonlocal captured_payload
        captured_payload = payload
        return {"id": "test-uuid"}

    # Necessary mocks to get past validation
    monkeypatch.setattr(review_model.ReviewModel, "insert_review", fake_insert_review)
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda s, slug: {"slug": slug},
    )
    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", lambda s, slug: []
    )
    monkeypatch.setattr(
        college_model.CollegeModel, "update_college", lambda s, slug, data: None
    )

    review = ReviewAnswers(answers={"college_slug": "test-college"})

    ReviewService.submit_review(review, "real-user-id-456")

    # check if captured payload get the user_id?
    assert captured_payload["user_id"] == "real-user-id-456"
    assert "college_slug" in captured_payload


def test_user_id_in_allowed_columns():
    # This directly tests the class configuration
    assert "user_id" in ReviewService.ALLOWED_INSERT_COLUMNS


def test_submit_review_fails_without_user_id():
    review = ReviewAnswers(answers={"college_slug": "state-university"})

    # Simulating the case where the user_id is None or empty, assert there is an error
    with pytest.raises(TypeError):
        # This mimics a call where the 'user_id' argument is missing
        ReviewService.submit_review(review)


def test_get_reviews_by_college_formats_reviews(monkeypatch):
    monkeypatch.setenv("EXPOSE_REVIEW_IDENTITIES", "true")

    def fake_get_reviews_by_college(self, criteria):
        return [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "college_slug": criteria.college_slug,
                "created_at": "2024-01-01T12:00:00+00:00",
                "share_accommodations": "Some accommodations",
                "share_challenges": "Some challenge",
                "share_positive": "Some positive",
                "share_community_groups": "Some groups",
                "show_accommodations": True,
                "show_challenges": True,
                "show_positive": True,
                "show_groups": True,
                "lgbtq_identity": ["Lesbian", "Transgender"],
                "poc_identity": ["Black", "Asian"],
                "disability_identity": ["ADHD", "Black"],
            }
        ]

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
            },
            {
                "campus_safety": 3,
                "peer_inclusivity": 3,
                "institution_inclusivity": 3,
                "student_language": 3,
                "staff_language": 3,
                "disability_community_access": 3,
                "accommodations_reliability": 3,
                "campus_accessibility": 3,
            },
        ]

    monkeypatch.setattr(
        review_model.ReviewModel, "get_reviews_by_college", fake_get_reviews_by_college
    )
    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", fake_get_ratings_rows
    )

    result = ReviewService.get_reviews_by_college(
        ReviewRequest(college_slug="state-university")
    )

    assert len(result) == 1
    review = result[0]
    assert review["college_slug"] == "state-university"
    assert review["review_date"] == "2024-01-01"
    assert review["share_accommodations_text"] == "Some accommodations"
    assert review["share_challenges_text"] == "Some challenge"
    assert review["share_positive_text"] == "Some positive"
    assert review["share_groups_text"] == "Some groups"
    assert review["identities"] == [
        "Lesbian",
        "Transgender",
        "Black",
        "Asian",
        "ADHD",
    ]


def test_get_reviews_by_college_hides_private_sections(monkeypatch):
    monkeypatch.setenv("EXPOSE_REVIEW_IDENTITIES", "true")

    def fake_get_reviews_by_college(self, criteria):
        return [
            {
                "id": "22222222-2222-2222-2222-222222222222",
                "college_slug": criteria.college_slug,
                "created_at": "2024-01-02T08:00:00+00:00",
                "share_accommodations": "Should not show",
                "share_challenges": "Should not show",
                "share_positive": None,
                "share_community_groups": "Should not show",
                "show_accommodations": False,
                "show_challenges": False,
                "show_positive": True,
                "show_groups": False,
                "lgbtq_identity": None,
                "poc_identity": None,
                "disability_identity": None,
            }
        ]

    def fake_get_ratings_rows(self, slug):
        return [
            {
                "campus_safety": 2,
                "peer_inclusivity": 2,
                "institution_inclusivity": 2,
                "student_language": 2,
                "staff_language": 2,
                "disability_community_access": 2,
                "accommodations_reliability": 2,
                "campus_accessibility": 2,
            }
        ]

    monkeypatch.setattr(
        review_model.ReviewModel, "get_reviews_by_college", fake_get_reviews_by_college
    )
    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", fake_get_ratings_rows
    )

    result = ReviewService.get_reviews_by_college(
        ReviewRequest(college_slug="state-university")
    )

    assert len(result) == 1
    review = result[0]
    assert review["review_date"] == "2024-01-02"
    assert review["share_accommodations_text"] == ""
    assert review["share_challenges_text"] == ""
    assert review["share_positive_text"] == ""
    assert review["share_groups_text"] == ""
    assert review["identities"] == []


def test_get_reviews_by_college_hides_identities_when_flag_disabled(monkeypatch):
    monkeypatch.setenv("EXPOSE_REVIEW_IDENTITIES", "false")

    def fake_get_reviews_by_college(self, criteria):
        return [
            {
                "id": "44444444-4444-4444-4444-444444444444",
                "college_slug": criteria.college_slug,
                "created_at": "2024-01-03T08:00:00+00:00",
                "share_accommodations": "Some accommodations",
                "share_challenges": "Some challenge",
                "share_positive": "Some positive",
                "share_community_groups": "Some groups",
                "show_accommodations": True,
                "show_challenges": True,
                "show_positive": True,
                "show_groups": True,
                "lgbtq_identity": ["Lesbian"],
                "poc_identity": ["Black"],
                "disability_identity": ["ADHD"],
            }
        ]

    def fake_get_ratings_rows(self, slug):
        return [
            {
                "campus_safety": 3,
                "peer_inclusivity": 3,
                "institution_inclusivity": 3,
                "student_language": 3,
                "staff_language": 3,
                "disability_community_access": 3,
                "accommodations_reliability": 3,
                "campus_accessibility": 3,
            }
        ]

    monkeypatch.setattr(
        review_model.ReviewModel, "get_reviews_by_college", fake_get_reviews_by_college
    )
    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", fake_get_ratings_rows
    )

    result = ReviewService.get_reviews_by_college(
        ReviewRequest(college_slug="state-university")
    )

    assert len(result) == 1
    review = result[0]
    assert review["identities"] == []
