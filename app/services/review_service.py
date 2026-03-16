# Contains business logic for handling reviews
import os
from typing import Optional

from app.models.college_model import CollegeModel
from app.schemas.review_schema import ReviewAnswers, ReviewRequest
from app.models.review_model import ReviewModel


class ReviewService:
    """Business logic for handling reviews"""

    # Columns allowed to be inserted into the database
    ALLOWED_INSERT_COLUMNS = {
        "user_id",
        "college_slug",
        "attendance_years-start",
        "attendance_years-end",
        "use_a11y_services",
        "is_lgbtq",
        "lgbtq_identity",
        "is_poc",
        "poc_identity",
        "is_disabled",
        "disability_identity",
        "campus_safety",
        "peer_inclusivity",
        "institution_inclusivity",
        "student_language",
        "staff_language",
        "campus_accessibility",
        "disability_community_access",
        "accommodations_reliability",
        "share_accommodations",
        "share_positive",
        "share_challenges",
        "share_community_groups",
    }

    """Handles review submission and validation"""

    @staticmethod
    def _should_include_identities() -> bool:
        return os.getenv("EXPOSE_REVIEW_IDENTITIES", "false").lower() == "true"

    @staticmethod
    def submit_review(review: ReviewAnswers, user_id: str):
        # Validate and process the review data, ensures only allowed columns are included
        payload = ReviewService._sanitize_review_data(review)
        # result: {"college_slug": "example-college", "attendance_years-start": 2020, ...}

        # add user_id to the payload for review insertion
        payload["user_id"] = user_id

        # Ensure the college slug is present
        college_slug = payload.get("college_slug")
        if not college_slug:
            raise ValueError("College slug is required")

        # Confirm college response is for a valid college
        if not CollegeModel().get_college_by_slug(college_slug):
            raise ValueError("Invalid college slug")

        # Tell model to insert the review
        review_submitted = ReviewModel().insert_review(payload)
        review_id = (
            review_submitted.get("id") if isinstance(review_submitted, dict) else None
        )

        # Update college's average ratings based on latest reviews
        ratings_rows = ReviewModel().get_ratings_rows(college_slug)
        avg_scores = ReviewService._calculate_avg_scores(ratings_rows)
        num_reviews = ReviewService.get_num_reviews(college_slug)
        CollegeModel().update_college(
            college_slug,
            {
                "safety_overall": avg_scores.get("safety_overall"),
                "inclusivity_overall": avg_scores.get("inclusivity_overall"),
                "a11y_overall": avg_scores.get("a11y_overall"),
                "num_reviews": num_reviews,
            },
        )

        return {
            "message": "Review submitted successfully",
            "id": review_id,
        }

    @staticmethod
    def get_reviews_by_college(criteria: ReviewRequest):
        """Retrieve and format reviews for a given college slug."""
        raw_data = ReviewModel().get_reviews_by_college(criteria)
        formatted_reviews = []

        # Get the overall scores for a11y, inclusion, safety
        ratings_rows = ReviewModel().get_ratings_rows(criteria.college_slug)
        avg_scores = ReviewService._calculate_avg_scores(ratings_rows)

        for review in raw_data:
            created_at = review.get("created_at")
            review_date = created_at[0:10] if isinstance(created_at, str) else ""

            identities = []
            if ReviewService._should_include_identities():
                identities = list(
                    dict.fromkeys(
                        value
                        for field in [
                            "lgbtq_identity",
                            "poc_identity",
                            "disability_identity",
                        ]
                        for value in (review.get(field) or [])
                    )
                )

            # Format review data to be as expected by frontend
            formatted_review = {
                "id": review.get("id"),
                "college_slug": review.get("college_slug"),
                "review_date": review_date,
                # Only share the true written response if corresponding show is true
                "share_accommodations_text": (
                    review.get("share_accommodations") or ""
                    if review.get("show_accommodations")
                    else ""
                ),
                "share_challenges_text": (
                    review.get("share_challenges") or ""
                    if review.get("show_challenges")
                    else ""
                ),
                "share_positive_text": (
                    review.get("share_positive") or ""
                    if review.get("show_positive")
                    else ""
                ),
                "share_groups_text": (
                    review.get("share_community_groups") or ""
                    # Only share the true written response if show_groups is true
                    if review.get("show_groups")
                    else ""
                ),
                # group ratings to match frontend rating type
                "ratings": {
                    "a11y_overall": avg_scores.get("a11y_overall"),
                    "safety_overall": avg_scores.get("safety_overall"),
                    "inclusivity_overall": avg_scores.get("inclusivity_overall"),
                },
                # identities are included only when feature flag is enabled
                "identities": identities,
            }

            formatted_reviews.append(formatted_review)

        return formatted_reviews

    @staticmethod
    def get_num_reviews(college_slug: str):
        return ReviewModel().get_num_reviews(college_slug)

    @staticmethod
    def _sanitize_review_data(review: ReviewAnswers):
        return {
            key: value
            for key, value in review.answers.items()
            if key in ReviewService.ALLOWED_INSERT_COLUMNS
        }

    @staticmethod
    def _calculate_avg_scores(rows):
        def _round_score(value):
            return round(value, 1) if value is not None else None

        def _row_avg(values):
            nums = [v for v in values if v is not None]
            return sum(nums) / len(nums) if nums else None

        safety_values = [
            r.get("campus_safety") for r in rows if r.get("campus_safety") is not None
        ]
        safety_score = (
            sum(safety_values) / len(safety_values) if safety_values else None
        )

        inclusivity_row_avgs = []
        accessibility_row_avgs = []
        for r in rows:
            inclusivity_row_avgs.append(
                _row_avg(
                    [
                        r.get("peer_inclusivity"),
                        r.get("institution_inclusivity"),
                        r.get("student_language"),
                        r.get("staff_language"),
                    ]
                )
            )
            accessibility_row_avgs.append(
                _row_avg(
                    [
                        r.get("disability_community_access"),
                        r.get("accommodations_reliability"),
                        r.get("campus_accessibility"),
                    ]
                )
            )

        inclusivity_values = [v for v in inclusivity_row_avgs if v is not None]
        accessibility_values = [v for v in accessibility_row_avgs if v is not None]

        inclusivity_score = (
            sum(inclusivity_values) / len(inclusivity_values)
            if inclusivity_values
            else None
        )
        accessibility_score = (
            sum(accessibility_values) / len(accessibility_values)
            if accessibility_values
            else None
        )

        return {
            "safety_overall": _round_score(safety_score),
            "inclusivity_overall": _round_score(inclusivity_score),
            "a11y_overall": _round_score(accessibility_score),
        }
