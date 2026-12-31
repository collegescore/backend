# Contains business logic for handling reviews
import json
import os
from typing import Any, Dict, List, Optional

from app.db import using_test_tables
from app.models.college_model import CollegeModel
from app.schemas.review_schema import ReviewAnswers, ReviewRequest
from app.models.review_model import ReviewModel


class ReviewService:
    """Business logic for handling reviews"""

    # Category rating question IDs mapped to normalized category keys
    CATEGORY_RATING_MAPPINGS = {
        "disability_services_rating": "disability_services",
        "academic_accommodations_rating": "academic_accommodations",
        "academic_accomodations_rating": "academic_accommodations",  # legacy typo alias
        "physical_accessibility_rating": "physical_accessibility",
        "accessible_housing_rating": "accessible_housing",
        "transportation_rating": "transportation",
        "digital_accessibility_rating": "digital_accessibility",
        "lgbtq_inclusion_rating": "lgbtq_inclusion",
        "racial_cultural_inclusion_rating": "racial_cultural_inclusion",
        "religious_tolerance_rating": "religious_tolerance",
        "campus_diversity_rating": "campus_diversity",
        "peer_support_rating": "peer_support",
        "liberal_climate_rating": "liberal_climate",
    }

    ALLOWED_CATEGORY_KEYS = set(CATEGORY_RATING_MAPPINGS.values())

    ALLOWED_TOPICS = {
        "Disability services",
        "Physical accessibility",
        "Housing",
        "Transportation",
        "LGBTQ+ inclusion",
        "Safety",
        "Academic accommodations",
        "Campus culture",
        # Snake_case aliases
        "disability_services",
        "physical_accessibility",
        "housing",
        "transportation",
        "lgbtq_inclusion",
        "safety",
        "academic_accommodations",
        "academic_accomodations",
        "campus_culture",
    }

    ALLOWED_RELATIONSHIPS = {
        "Current student",
        "Former student / Alumni",
        "Faculty",
        "Staff",
        "Other",
        # Snake_case aliases
        "current_student",
        "former_student",
        "alumni",
        "faculty",
        "staff",
        "other",
    }

    ALLOWED_AGE_CATEGORIES = {"18-25", "26-35", "36-50", "50+"}

    ALLOWED_RACE_ETHNICITIES = {
        "White",
        "Black / African American",
        "Hispanic / Latino",
        "Asian",
        "Native American / Alaska Native",
        "Native Hawaiian / Pacific Islander",
        "Middle Eastern / North African",
        "Mixed race / Multiracial",
        "Other",
    }

    ALLOWED_YES_NO = {"yes", "no", "Yes", "No", True, False}

    # Columns allowed to be inserted into the database (both legacy and revised 4-step schema)
    ALLOWED_INSERT_COLUMNS = {
        "user_id",
        "college_slug",
        # Legacy columns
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
        # Revised 4-step columns
        "relationship_to_university",
        "attendance_years_start",
        "attendance_years_end",
        "accessibility_rating",
        "safety_rating",
        "inclusivity_rating",
        "experience_text",
        "topics",
        "category_ratings",
        "age_category",
        "race_ethnicity",
        "race_ethnicity_text",
        "first_generation_student",
    }

    """Handles review submission and validation"""

    @staticmethod
    def _should_include_identities() -> bool:
        # If unset, show identities only for test data, never for real reviews.
        setting = os.getenv("EXPOSE_REVIEW_IDENTITIES", "").strip().lower()
        if not setting:
            return using_test_tables()
        return setting == "true"

    @staticmethod
    def _validate_rating(name: str, value: Any) -> Optional[float]:
        if value is None:
            return None
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid rating value for {name}")
        if num < 1 or num > 5:
            raise ValueError(f"Rating for {name} must be between 1 and 5")
        return num

    @staticmethod
    def submit_review(review: ReviewAnswers, user_id: str):
        # Validate and process the review data, ensures only allowed columns are included
        payload = ReviewService._sanitize_review_data(review)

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
        category_averages = ReviewService._calculate_category_rating_averages(
            ratings_rows
        )
        num_reviews = ReviewService.get_num_reviews(college_slug)
        college_update: Dict[str, Any] = {
            "safety_overall": avg_scores.get("safety_overall"),
            "inclusivity_overall": avg_scores.get("inclusivity_overall"),
            "a11y_overall": avg_scores.get("a11y_overall"),
            "num_reviews": num_reviews,
        }
        if category_averages:
            college_update["category_rating_averages"] = category_averages
        CollegeModel().update_college(college_slug, college_update)

        return {
            "message": "Review submitted successfully",
            "id": review_id,
        }

    @staticmethod
    def get_reviews_by_college(criteria: ReviewRequest):
        """Retrieve and format reviews for a given college slug."""
        raw_data = ReviewModel().get_reviews_by_college(criteria)
        formatted_reviews = []
        include_identities = ReviewService._should_include_identities()

        for review in raw_data:
            created_at = review.get("created_at")
            review_date = created_at[0:10] if isinstance(created_at, str) else ""

            identities: List[str] = []
            reviewer_context: Optional[Dict[str, Any]] = None

            if include_identities:
                show_identity_text = bool(review.get("show_identity_text"))

                # Legacy array-typed identity tags were constrained multi-select options;
                # free-text string identity answers require explicit moderation (show_identity_text).
                raw_identities: List[str] = []
                for field in ["lgbtq_identity", "poc_identity", "disability_identity"]:
                    val = review.get(field)
                    if isinstance(val, list):
                        raw_identities.extend(str(v) for v in val if v)
                    elif isinstance(val, str) and val.strip() and show_identity_text:
                        raw_identities.append(val.strip())
                identities = list(dict.fromkeys(raw_identities))

                def _moderated_identity_str(val: Any) -> Optional[str]:
                    if isinstance(val, list):
                        joined = ", ".join(str(v) for v in val if v)
                        return joined or None
                    if isinstance(val, str) and val.strip() and show_identity_text:
                        return val.strip()
                    return None

                context_candidate = {
                    "age_category": (
                        review.get("age_category")
                        if review.get("age_category")
                        in ReviewService.ALLOWED_AGE_CATEGORIES
                        else None
                    ),
                    "race_ethnicity": (
                        review.get("race_ethnicity")
                        if review.get("race_ethnicity")
                        in ReviewService.ALLOWED_RACE_ETHNICITIES
                        else None
                    ),
                    "race_ethnicity_text": _moderated_identity_str(
                        review.get("race_ethnicity_text")
                    ),
                    "first_generation_student": review.get("first_generation_student"),
                    "use_a11y_services": review.get("use_a11y_services"),
                    "is_disabled": review.get("is_disabled"),
                    "disability_identity": _moderated_identity_str(
                        review.get("disability_identity")
                    ),
                    "is_lgbtq": review.get("is_lgbtq"),
                    "lgbtq_identity": _moderated_identity_str(
                        review.get("lgbtq_identity")
                    ),
                }
                if any(v is not None and v != "" for v in context_candidate.values()):
                    reviewer_context = context_candidate

            # Parse optional category_ratings (JSON string or dict), skipping malformed or unallowed entries
            raw_cat = review.get("category_ratings")
            parsed_cat: Optional[Dict[str, Any]] = None
            if isinstance(raw_cat, dict):
                parsed_cat = raw_cat
            elif isinstance(raw_cat, str) and raw_cat.strip():
                try:
                    loaded = json.loads(raw_cat)
                    if isinstance(loaded, dict):
                        parsed_cat = loaded
                except json.JSONDecodeError:
                    parsed_cat = None

            category_ratings: Optional[Dict[str, float]] = None
            if parsed_cat:
                clean_cat: Dict[str, float] = {}
                for cat_k, cat_v in parsed_cat.items():
                    norm_k = (
                        "academic_accommodations"
                        if cat_k == "academic_accomodations"
                        else str(cat_k)
                    )
                    if norm_k not in ReviewService.ALLOWED_CATEGORY_KEYS:
                        continue
                    if isinstance(cat_v, bool) or cat_v is None:
                        continue
                    try:
                        num_v = float(cat_v)
                    except (TypeError, ValueError):
                        continue
                    if 1 <= num_v <= 5:
                        clean_cat[norm_k] = num_v
                if clean_cat:
                    category_ratings = clean_cat

            # Parse optional topics (list or comma-separated string), filtered to allowlist
            raw_topics = review.get("topics")
            topics: Optional[List[str]] = None
            if isinstance(raw_topics, list):
                filtered_topics = [
                    str(t).strip()
                    for t in raw_topics
                    if str(t).strip() in ReviewService.ALLOWED_TOPICS
                ]
                topics = filtered_topics or None
            elif isinstance(raw_topics, str) and raw_topics.strip():
                filtered_topics = [
                    t.strip()
                    for t in raw_topics.split(",")
                    if t.strip() in ReviewService.ALLOWED_TOPICS
                ]
                topics = filtered_topics or None

            raw_rel = review.get("relationship_to_university")
            safe_relationship = (
                raw_rel if raw_rel in ReviewService.ALLOWED_RELATIONSHIPS else None
            )

            # Compute THIS reviewer's own scores (never fall back to the college-wide average)
            per_review_scores = ReviewService._calculate_avg_scores([review])
            a11y_score = per_review_scores.get("a11y_overall")
            safety_score = per_review_scores.get("safety_overall")
            inclusivity_score = per_review_scores.get("inclusivity_overall")

            # Format review data to be as expected by frontend
            formatted_review = {
                "id": review.get("id"),
                "college_slug": review.get("college_slug"),
                "review_date": review_date,
                # Legacy written responses gated by moderation flags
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
                    if review.get("show_groups")
                    else ""
                ),
                # Revised 4-step fields (experience_text gated by show_experience)
                "relationship_to_university": safe_relationship,
                "attendance_start_year": (
                    review.get("attendance_years_start")
                    if review.get("attendance_years_start") is not None
                    else review.get("attendance_years-start")
                ),
                "attendance_end_year": (
                    review.get("attendance_years_end")
                    if review.get("attendance_years_end") is not None
                    else review.get("attendance_years-end")
                ),
                "experience_text": (
                    review.get("experience_text") or ""
                    if review.get("show_experience")
                    else ""
                ),
                "topics": topics,
                "category_ratings": category_ratings,
                "reviewer_context": reviewer_context,
                # group ratings to match frontend rating type
                "ratings": {
                    "a11y_overall": a11y_score,
                    "safety_overall": safety_score,
                    "inclusivity_overall": inclusivity_score,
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
    def _sanitize_review_data(review: ReviewAnswers) -> Dict[str, Any]:
        payload: Dict[str, Any] = {}
        category_ratings: Dict[str, float] = {}

        for key, value in review.answers.items():
            # Map individual *_rating category fields into category_ratings JSON dict
            if key in ReviewService.CATEGORY_RATING_MAPPINGS:
                validated = ReviewService._validate_rating(key, value)
                if validated is not None:
                    category_ratings[ReviewService.CATEGORY_RATING_MAPPINGS[key]] = (
                        validated
                    )
                continue

            if key not in ReviewService.ALLOWED_INSERT_COLUMNS:
                continue

            if key in ("accessibility_rating", "safety_rating", "inclusivity_rating"):
                validated = ReviewService._validate_rating(key, value)
                if validated is not None:
                    payload[key] = validated
            elif key == "category_ratings":
                if value is None:
                    continue
                if isinstance(value, str):
                    try:
                        value = json.loads(value)
                    except json.JSONDecodeError:
                        raise ValueError("category_ratings must be a valid JSON object")
                if not isinstance(value, dict):
                    raise ValueError("category_ratings must be a JSON object")
                for cat_key, cat_val in value.items():
                    norm_key = (
                        "academic_accommodations"
                        if cat_key == "academic_accomodations"
                        else cat_key
                    )
                    if norm_key not in ReviewService.ALLOWED_CATEGORY_KEYS:
                        raise ValueError(f"Invalid category rating key: {cat_key}")
                    validated = ReviewService._validate_rating(norm_key, cat_val)
                    if validated is not None:
                        category_ratings[norm_key] = validated
            elif key == "topics":
                if value is None:
                    continue
                if not isinstance(value, list):
                    raise ValueError("topics must be a list of allowed topic names")
                invalid_topics = [
                    t
                    for t in value
                    if not isinstance(t, str) or t not in ReviewService.ALLOWED_TOPICS
                ]
                if invalid_topics:
                    raise ValueError(f"Invalid topic(s): {invalid_topics}")
                payload[key] = value
            elif key == "relationship_to_university":
                if value is None:
                    continue
                if value not in ReviewService.ALLOWED_RELATIONSHIPS:
                    raise ValueError(f"Invalid relationship_to_university: {value}")
                payload[key] = value
            elif key == "age_category":
                if value is None:
                    continue
                if value not in ReviewService.ALLOWED_AGE_CATEGORIES:
                    raise ValueError(f"Invalid age_category: {value}")
                payload[key] = value
            elif key == "race_ethnicity":
                if value is None:
                    continue
                if value not in ReviewService.ALLOWED_RACE_ETHNICITIES:
                    raise ValueError(f"Invalid race_ethnicity: {value}")
                payload[key] = value
            elif key in (
                "first_generation_student",
                "use_a11y_services",
                "is_disabled",
                "is_lgbtq",
            ):
                if value is None:
                    continue
                if value not in ReviewService.ALLOWED_YES_NO:
                    raise ValueError(f"Invalid value for {key}: {value}")
                payload[key] = value
            else:
                payload[key] = value

        if category_ratings:
            payload["category_ratings"] = category_ratings

        start_year = payload.get("attendance_years_start")
        end_year = payload.get("attendance_years_end")
        if start_year is not None and end_year is not None:
            try:
                start_int = int(start_year)
                end_int = int(end_year)
            except (TypeError, ValueError):
                raise ValueError("Attendance years must be valid integers")
            if end_int < start_int:
                raise ValueError(
                    "Attendance end year cannot be earlier than start year"
                )

        return payload

    @staticmethod
    def _calculate_avg_scores(rows):
        def _round_score(value):
            return round(value, 1) if value is not None else None

        def _row_avg(values):
            nums = [v for v in values if v is not None]
            return sum(nums) / len(nums) if nums else None

        safety_values = []
        inclusivity_row_avgs = []
        accessibility_row_avgs = []

        for r in rows:
            # Prefer new direct ratings when present; fall back to legacy composite ratings
            safety_val = (
                r.get("safety_rating")
                if r.get("safety_rating") is not None
                else r.get("campus_safety")
            )
            if safety_val is not None:
                safety_values.append(safety_val)

            if r.get("inclusivity_rating") is not None:
                inclusivity_row_avgs.append(r.get("inclusivity_rating"))
            else:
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

            if r.get("accessibility_rating") is not None:
                accessibility_row_avgs.append(r.get("accessibility_rating"))
            else:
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

        safety_score = (
            sum(safety_values) / len(safety_values) if safety_values else None
        )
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

    @staticmethod
    def _calculate_category_rating_averages(
        rows: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """Aggregate per-category average scores and contributor counts across review rows."""
        totals: Dict[str, float] = {}
        counts: Dict[str, int] = {}

        for row in rows:
            raw_cat = row.get("category_ratings")
            parsed: Optional[Dict[str, Any]] = None
            if isinstance(raw_cat, dict):
                parsed = raw_cat
            elif isinstance(raw_cat, str) and raw_cat.strip():
                try:
                    loaded = json.loads(raw_cat)
                    if isinstance(loaded, dict):
                        parsed = loaded
                except json.JSONDecodeError:
                    parsed = None
            if not parsed:
                continue

            for cat_key, cat_val in parsed.items():
                norm_key = (
                    "academic_accommodations"
                    if cat_key == "academic_accomodations"
                    else str(cat_key)
                )
                if norm_key not in ReviewService.ALLOWED_CATEGORY_KEYS:
                    continue
                if isinstance(cat_val, bool) or cat_val is None:
                    continue
                try:
                    num = float(cat_val)
                except (TypeError, ValueError):
                    continue
                if 1 <= num <= 5:
                    totals[norm_key] = totals.get(norm_key, 0.0) + num
                    counts[norm_key] = counts.get(norm_key, 0) + 1

        return {
            cat: {"average": round(totals[cat] / counts[cat], 2), "count": counts[cat]}
            for cat in totals
        }
