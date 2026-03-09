# Contains business logic for handling reviews
from app.models.college_model import CollegeModel
from app.schemas.review_schema import ReviewAnswers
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
        CollegeModel().update_college(
            college_slug,
            {
                "safety_overall": avg_scores.get("safety_overall"),
                "inclusivity_overall": avg_scores.get("inclusivity_overall"),
                "a11y_overall": avg_scores.get("a11y_overall"),
            },
        )

        return {
            "message": "Review submitted successfully",
            "id": review_id,
        }

    @staticmethod
    def _sanitize_review_data(review: ReviewAnswers):
        return {
            key: value
            for key, value in review.answers.items()
            if key in ReviewService.ALLOWED_INSERT_COLUMNS
        }

    @staticmethod
    def _calculate_avg_scores(rows):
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
            "safety_overall": safety_score,
            "inclusivity_overall": inclusivity_score,
            "a11y_overall": accessibility_score,
        }
