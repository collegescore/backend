# Contains business logic for handling reviews
from models.college_model import CollegeModel
from schemas.review_schema import ReviewAnswers
from models.review_model import ReviewModel

class ReviewService:
    """Business logic for handling reviews"""
    # Columns allowed to be inserted into the database
    ALLOWED_INSERT_COLUMNS = { 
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
        "share_accomodations",
        "share_positive",
        "share_challenges",
        "share_community_groups",
    }

    '''Handles review submission and validation'''
    @staticmethod
    def submit_review(review: ReviewAnswers):
        # Validate and process the review data, ensures only allowed columns are included
        payload = ReviewService._sanitize_review_data(review)
        #result: {"college_slug": "example-college", "attendance_years-start": 2020, ...}

        # Ensure the college slug is present
        college_slug = payload.get("college_slug")
        if not college_slug:
            raise ValueError("College slug is required")
        
        # TODO: Confirm college response is for a valid college
        if not CollegeModel().get_college_by_slug(college_slug):
            raise ValueError("Invalid college slug");
        
        #Tell model to insert the review
        review_submitted = ReviewModel().insert_review(payload)
        review_id = review_submitted.get("id") if isinstance(review_submitted, dict) else None

        # Update college's average ratings based on latest reviews
        avg_scores = ReviewModel().get_avg_ratings(college_slug)
        CollegeModel().update_college(college_slug, {
            "safety_overall": avg_scores.get("safety_score"),
            "inclusivity_overall": avg_scores.get("inclusivity_score"),
            "a11y_overall": avg_scores.get("accessibility_score"),
        })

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
    