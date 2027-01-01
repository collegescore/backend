# Contains business logic for handling reviews
from datetime import datetime, timedelta, timezone
import json
import os
from typing import Any, Dict, List, Optional

from app.models.college_model import CollegeModel
from app.privacy import (
    coarsen_attendance_years,
    coarsen_relationship,
    coarsen_review_date,
    get_aggregate_batch_size,
    get_aggregate_max_age_days,
    get_min_reviews_for_category,
    get_min_reviews_for_identity_group,
    get_min_reviews_for_scores,
)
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

    ALLOWED_DISABILITY_CATEGORIES = {
        "Visual Impairment",
        "Hearing Impairment",
        "Mobility Impairment",
        "Chronic Health Condition",
        "Learning Disability",
        "Mental Health Condition",
        "Neurodivergent Condition (e.g., Autism, ADHD)",
        "Other",
    }

    ALLOWED_IDENTITY_VISIBILITIES = {"public", "aggregates_only", "private"}

    # Older ratings that still count towards a college's averages
    LEGACY_RATING_COLUMNS = {
        "campus_safety",
        "peer_inclusivity",
        "institution_inclusivity",
        "student_language",
        "staff_language",
        "campus_accessibility",
        "disability_community_access",
        "accommodations_reliability",
    }

    # Answers in the reviewer's own words, and the most characters each can have
    TEXT_LIMITS = {
        "experience_text": 5000,
        "share_accommodations": 5000,
        "share_positive": 5000,
        "share_challenges": 5000,
        "share_community_groups": 5000,
        "race_ethnicity_text": 500,
        "disability_identity": 500,
        "lgbtq_identity": 500,
    }

    # Anything else is a short value, such as a year or a list of choices
    MAX_OTHER_LENGTH = 200
    MAX_OTHER_ITEMS = 50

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
        # Privacy & visibility controls
        "visibility",
        "share_identities",
        "disability_categories",
        "disability_visibility",
        "other_identities_visibility",
    }

    ALLOWED_SUBMIT_VISIBILITIES = {"public", "aggregates_only"}
    ALLOWED_ALL_VISIBILITIES = {"public", "aggregates_only", "withdrawn"}

    """Handles review submission and validation"""

    @staticmethod
    def _validate_rating(name: str, value: Any) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError(f"Invalid rating value for {name}")
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid rating value for {name}")
        if not 1 <= num <= 5:  # Also refuses NaN
            raise ValueError(f"Rating for {name} must be between 1 and 5")
        return num

    @staticmethod
    def _validate_text(name: str, value: Any) -> Optional[str]:
        """An answer in the reviewer's own words. Only text, so moderators see it."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"{name} must be text")
        limit = ReviewService.TEXT_LIMITS[name]
        if len(value) > limit:
            raise ValueError(
                f"{name} is too long: {len(value):,} characters. The limit is {limit:,}."
            )
        return value

    @staticmethod
    def _validate_other(name: str, value: Any) -> Any:
        """Keep values that have no rule of their own small"""
        items = value if isinstance(value, list) else [value]
        if (
            isinstance(value, dict)
            or len(items) > ReviewService.MAX_OTHER_ITEMS
            or any(len(str(item)) > ReviewService.MAX_OTHER_LENGTH for item in items)
        ):
            raise ValueError(f"Invalid value for {name}")
        return value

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

        # Queue batched aggregate refresh (every m new reviews or weekly, whichever comes first)
        ReviewService.record_college_review_change(college_slug)

        return {
            "message": "Review submitted successfully",
            "id": review_id,
        }

    @staticmethod
    def _is_refresh_overdue(last_aggregated_at: Any, now: datetime) -> bool:
        if not last_aggregated_at or not isinstance(last_aggregated_at, str):
            return False
        try:
            parsed = datetime.fromisoformat(last_aggregated_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (now - parsed) >= timedelta(days=get_aggregate_max_age_days())

    @staticmethod
    def record_college_review_change(college_slug: str, force: bool = False) -> bool:
        """Atomically increment pending updates and recompute public scores when batch size m or weekly window is met.

        Returns True if scores were refreshed immediately, False if deferred.
        """
        if force:
            ReviewService.refresh_college_scores(college_slug)
            return True

        counter_row = CollegeModel().increment_pending_updates(college_slug)
        pending = int(counter_row.get("pending_review_updates") or 0)
        now = datetime.now(timezone.utc)

        if pending >= get_aggregate_batch_size() or ReviewService._is_refresh_overdue(
            counter_row.get("last_aggregated_at"), now
        ):
            ReviewService.refresh_college_scores(
                college_slug, consumed_pending=pending
            )
            return True

        return False

    @staticmethod
    def refresh_due_colleges() -> List[str]:
        """Refresh all colleges with pending updates whose weekly refresh window has elapsed."""
        cutoff = datetime.now(timezone.utc) - timedelta(
            days=get_aggregate_max_age_days()
        )
        due = CollegeModel().get_colleges_pending_refresh(cutoff.isoformat())
        refreshed: List[str] = []
        for row in due:
            slug = row.get("slug")
            if slug:
                pending = int(row.get("pending_review_updates") or 0)
                ReviewService.refresh_college_scores(slug, consumed_pending=pending)
                refreshed.append(slug)
        return refreshed

    @staticmethod
    def refresh_college_scores(
        college_slug: str, consumed_pending: Optional[int] = None
    ) -> None:
        """Work out a college's averages and identity totals again, respecting k-thresholds and excluding rejected/withdrawn reviews.

        Reads consumed_pending BEFORE capturing snapshot_at and queries reviews with
        created_at <= snapshot_at so concurrent submissions are neither dropped from
        pending_review_updates nor published ahead of their aggregate snapshot.
        """
        if consumed_pending is None:
            try:
                college_row = CollegeModel().get_college_by_slug(college_slug)
                consumed_pending = int(college_row.get("pending_review_updates") or 0)
            except ValueError:
                consumed_pending = 0

        snapshot_at = datetime.now(timezone.utc).isoformat()
        try:
            ratings_rows = ReviewModel().get_ratings_rows(
                college_slug, created_before=snapshot_at
            )
        except ValueError:
            ratings_rows = []  # Every review was rejected or withdrawn

        num_reviews = len(ratings_rows)
        min_scores = get_min_reviews_for_scores()
        min_cat = get_min_reviews_for_category()
        min_id_group = get_min_reviews_for_identity_group()

        if num_reviews < min_scores:
            avg_scores: Dict[str, Any] = {
                "safety_overall": None,
                "inclusivity_overall": None,
                "a11y_overall": None,
            }
            cat_avgs = None
            identity_summary = None
        else:
            avg_scores = ReviewService._calculate_avg_scores(ratings_rows)
            all_cat_avgs = ReviewService._calculate_category_rating_averages(
                ratings_rows
            )
            gated_cats = {
                k: v for k, v in all_cat_avgs.items() if v.get("count", 0) >= min_cat
            }
            cat_avgs = gated_cats or None
            identity_summary = (
                ReviewService._calculate_identity_summary(
                    ratings_rows, min_group_size=min_id_group
                )
                or None
            )

        college_update: Dict[str, Any] = {
            **avg_scores,
            "num_reviews": num_reviews,
            "category_rating_averages": cat_avgs,
            "identity_summary": identity_summary,
            "last_aggregated_at": snapshot_at,
        }
        CollegeModel().apply_score_refresh(
            college_slug, college_update, consumed_pending=consumed_pending
        )

    @staticmethod
    def get_published_num_reviews(college_slug: str) -> int:
        """Return the last batched/published review count for a college, k-gated below the privacy threshold."""
        try:
            college = CollegeModel().get_college_by_slug(college_slug)
        except ValueError:
            return 0
        if not college:
            return 0
        count = int(college.get("num_reviews") or 0)
        if count < get_min_reviews_for_scores():
            return 0
        return count

    @staticmethod
    def get_reviews_by_college(criteria: ReviewRequest):
        """Retrieve and format public reviews for a given college slug.

        Enforces:
        - k-threshold gating using the college's published num_reviews
        - batching cutoff (only reviews created on or before last_aggregated_at)
        - quasi-identifier coarsening (YYYY-MM dates, attendance recency, rare-role bucketing)
        - no individual numeric ratings (prevents subtraction attacks on aggregates-only reviews)
        - no individual identity attributes (identities are published only as college-level totals)
        """
        try:
            college = CollegeModel().get_college_by_slug(criteria.college_slug)
        except ValueError:
            return []
        if not college:
            return []

        published_count = int(college.get("num_reviews") or 0)
        published_before = college.get("last_aggregated_at")
        if published_count < get_min_reviews_for_scores() or not published_before:
            return []

        raw_data = ReviewModel().get_reviews_by_college(
            criteria, published_before=published_before
        )
        role_counts = ReviewModel().get_role_counts(
            criteria.college_slug, published_before=published_before
        )
        formatted_reviews = []

        for review in raw_data:
            review_date = coarsen_review_date(review.get("created_at"))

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
                coarsen_relationship(raw_rel, role_counts=role_counts)
                if raw_rel in ReviewService.ALLOWED_RELATIONSHIPS
                else None
            )

            raw_start_year = (
                review.get("attendance_years_start")
                if review.get("attendance_years_start") is not None
                else review.get("attendance_years-start")
            )
            raw_end_year = (
                review.get("attendance_years_end")
                if review.get("attendance_years_end") is not None
                else review.get("attendance_years-end")
            )
            attendance_recency = coarsen_attendance_years(raw_start_year, raw_end_year)

            # Build optional reviewer_context according to per-review split opt-in controls:
            # - disability_visibility == "public": disability categories & access-service context
            # - other_identities_visibility == "public": age, race/ethnicity, LGBTQ+, first-gen
            # Free-text identity descriptions still require moderator approval (show_identity_text).
            show_disability_card = review.get("disability_visibility") == "public"
            show_other_id_card = review.get("other_identities_visibility") == "public"
            show_identity_text = bool(review.get("show_identity_text"))

            def _moderated_identity_str(val: Any) -> Optional[str]:
                if not show_identity_text:
                    return None
                if isinstance(val, list):
                    joined = ", ".join(str(v) for v in val if v)
                    return joined or None
                if isinstance(val, str) and val.strip():
                    return val.strip()
                return None

            context_candidate: Dict[str, Any] = {}
            if show_disability_card:
                raw_dc = review.get("disability_categories")
                clean_dc = (
                    [
                        str(c).strip()
                        for c in raw_dc
                        if str(c).strip() in ReviewService.ALLOWED_DISABILITY_CATEGORIES
                    ]
                    if isinstance(raw_dc, list)
                    else []
                )
                context_candidate.update(
                    {
                        "use_a11y_services": review.get("use_a11y_services"),
                        "is_disabled": review.get("is_disabled"),
                        "disability_categories": clean_dc or None,
                        "disability_identity": _moderated_identity_str(
                            review.get("disability_identity")
                        ),
                    }
                )
            if show_other_id_card:
                context_candidate.update(
                    {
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
                        "first_generation_student": review.get(
                            "first_generation_student"
                        ),
                        "is_lgbtq": review.get("is_lgbtq"),
                        "lgbtq_identity": _moderated_identity_str(
                            review.get("lgbtq_identity")
                        ),
                    }
                )

            reviewer_context = (
                context_candidate
                if any(v is not None and v != "" for v in context_candidate.values())
                else None
            )

            # Format review data for public display:
            # - Exact ratings & category_ratings are omitted to prevent subtraction attacks against aggregates-only reviews.
            # - reviewer_context only contains fields the reviewer explicitly opted to show on their public review.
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
                # Revised 4-step fields (experience_text gated by show_experience; exact years coarsened)
                "relationship_to_university": safe_relationship,
                "attendance_start_year": None,
                "attendance_end_year": None,
                "attendance_recency": attendance_recency,
                "experience_text": (
                    review.get("experience_text") or ""
                    if review.get("show_experience")
                    else ""
                ),
                "topics": topics,
                "category_ratings": None,
                "reviewer_context": reviewer_context,
                "ratings": {
                    "a11y_overall": None,
                    "safety_overall": None,
                    "inclusivity_overall": None,
                },
                "identities": [],
            }

            formatted_reviews.append(formatted_review)

        return formatted_reviews

    @staticmethod
    def _format_my_review(
        review: Dict[str, Any], college_names: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        created_at = review.get("created_at")
        review_date = created_at[0:10] if isinstance(created_at, str) else ""
        slug = review.get("college_slug") or ""
        per_review_scores = ReviewService._calculate_avg_scores([review])
        raw_topics = review.get("topics")
        topics = raw_topics if isinstance(raw_topics, list) else None
        visibility = review.get("visibility") or "public"
        if visibility not in ReviewService.ALLOWED_ALL_VISIBILITIES:
            visibility = "public"
        disability_vis = review.get("disability_visibility") or (
            "aggregates_only" if review.get("share_identities") else "private"
        )
        if disability_vis not in ReviewService.ALLOWED_IDENTITY_VISIBILITIES:
            disability_vis = "private"
        other_id_vis = review.get("other_identities_visibility") or (
            "aggregates_only" if review.get("share_identities") else "private"
        )
        if other_id_vis not in ReviewService.ALLOWED_IDENTITY_VISIBILITIES:
            other_id_vis = "private"
        raw_dc = review.get("disability_categories")
        disability_categories = raw_dc if isinstance(raw_dc, list) else None
        return {
            "id": review.get("id"),
            "college_slug": slug,
            "college_name": (college_names or {}).get(slug),
            "review_date": review_date,
            "visibility": visibility,
            "share_identities": bool(
                review.get("share_identities", False)
                or disability_vis != "private"
                or other_id_vis != "private"
            ),
            "disability_visibility": disability_vis,
            "other_identities_visibility": other_id_vis,
            "disability_categories": disability_categories,
            "rejected": bool(review.get("rejected", False)),
            "reviewed_by_mod": bool(review.get("reviewed_by_mod", False)),
            "show_experience": bool(review.get("show_experience", False)),
            "relationship_to_university": review.get("relationship_to_university"),
            "experience_text": review.get("experience_text"),
            "topics": topics,
            "ratings": {
                "a11y_overall": per_review_scores.get("a11y_overall"),
                "safety_overall": per_review_scores.get("safety_overall"),
                "inclusivity_overall": per_review_scores.get("inclusivity_overall"),
            },
        }

    @staticmethod
    def get_my_reviews(user_id: str) -> List[Dict[str, Any]]:
        """List all reviews submitted by the signed-in user."""
        rows = ReviewModel().get_reviews_by_user(user_id)
        if not rows:
            return []
        slugs = list(
            dict.fromkeys(r["college_slug"] for r in rows if r.get("college_slug"))
        )
        college_names: Dict[str, str] = {}
        if slugs:
            try:
                colleges = CollegeModel().get_colleges_by_slugs(slugs)
                college_names = {
                    c["slug"]: c.get("name", c["slug"])
                    for c in colleges
                    if c.get("slug")
                }
            except Exception:
                college_names = {}
        return [ReviewService._format_my_review(r, college_names) for r in rows]

    @staticmethod
    def update_my_review(
        user_id: str,
        review_id: str,
        visibility: Optional[str] = None,
        share_identities: Optional[bool] = None,
        disability_visibility: Optional[str] = None,
        other_identities_visibility: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update visibility and/or identity-sharing consent on a user's own review."""
        existing = ReviewModel().get_review_by_id_for_user(review_id, user_id)
        changes: Dict[str, Any] = {}

        if visibility is not None:
            if visibility not in ReviewService.ALLOWED_ALL_VISIBILITIES:
                raise ValueError(f"Invalid visibility: {visibility}")
            changes["visibility"] = visibility

        if share_identities is not None:
            changes["share_identities"] = bool(share_identities)

        if disability_visibility is not None:
            if disability_visibility not in ReviewService.ALLOWED_IDENTITY_VISIBILITIES:
                raise ValueError(
                    f"Invalid disability_visibility: {disability_visibility}"
                )
            changes["disability_visibility"] = disability_visibility

        if other_identities_visibility is not None:
            if (
                other_identities_visibility
                not in ReviewService.ALLOWED_IDENTITY_VISIBILITIES
            ):
                raise ValueError(
                    f"Invalid other_identities_visibility: {other_identities_visibility}"
                )
            changes["other_identities_visibility"] = other_identities_visibility

        if not changes:
            raise ValueError("No valid fields provided to update")

        updated = ReviewModel().update_review_for_user(review_id, user_id, changes)

        # Queue an aggregate refresh if withdrawn status or aggregate identity inclusion changed
        old_vis = existing.get("visibility") or "public"
        new_vis = updated.get("visibility") or "public"
        old_dis_agg = (existing.get("disability_visibility") or "private") != "private"
        new_dis_agg = (updated.get("disability_visibility") or "private") != "private"
        old_oth_agg = (
            existing.get("other_identities_visibility") or "private"
        ) != "private"
        new_oth_agg = (
            updated.get("other_identities_visibility") or "private"
        ) != "private"
        old_share_id = bool(existing.get("share_identities", False))
        new_share_id = bool(updated.get("share_identities", False))
        if (
            (old_vis == "withdrawn") != (new_vis == "withdrawn")
            or (old_share_id != new_share_id)
            or (old_dis_agg != new_dis_agg)
            or (old_oth_agg != new_oth_agg)
        ):
            slug = updated.get("college_slug")
            if slug:
                ReviewService.record_college_review_change(slug)

        college_names: Dict[str, str] = {}
        slug = updated.get("college_slug")
        if slug:
            try:
                colleges = CollegeModel().get_colleges_by_slugs([slug])
                college_names = {
                    c["slug"]: c.get("name", c["slug"])
                    for c in colleges
                    if c.get("slug")
                }
            except Exception:
                college_names = {}
        return ReviewService._format_my_review(updated, college_names)

    @staticmethod
    def delete_my_review(user_id: str, review_id: str) -> Dict[str, str]:
        """Permanently delete a user's own review and queue an aggregate refresh."""
        deleted = ReviewModel().delete_review_for_user(review_id, user_id)
        slug = deleted.get("college_slug")
        if slug:
            ReviewService.record_college_review_change(slug)
        return {"message": "Review deleted"}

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
            elif key in ReviewService.LEGACY_RATING_COLUMNS:
                # Saved as it was sent, because these columns may hold whole numbers
                if ReviewService._validate_rating(key, value) is not None:
                    payload[key] = value
            elif key in ReviewService.TEXT_LIMITS:
                text = ReviewService._validate_text(key, value)
                if text is not None:
                    payload[key] = text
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
            elif key == "visibility":
                if value is None:
                    continue
                if not isinstance(value, str):
                    raise ValueError(f"Invalid visibility: {value}")
                norm_vis = value.strip().lower()
                if norm_vis not in ReviewService.ALLOWED_SUBMIT_VISIBILITIES:
                    raise ValueError("visibility must be 'public' or 'aggregates_only'")
                payload["visibility"] = norm_vis
            elif key == "disability_categories":
                if value is None:
                    continue
                if not isinstance(value, list):
                    raise ValueError(
                        "disability_categories must be a list of allowed disability categories"
                    )
                invalid_cats = [
                    c
                    for c in value
                    if not isinstance(c, str)
                    or c not in ReviewService.ALLOWED_DISABILITY_CATEGORIES
                ]
                if invalid_cats:
                    raise ValueError(f"Invalid disability category(s): {invalid_cats}")
                payload[key] = value
            elif key in ("disability_visibility", "other_identities_visibility"):
                if value is None:
                    continue
                if not isinstance(value, str):
                    raise ValueError(f"Invalid {key}: {value}")
                norm_id_vis = value.strip().lower()
                if norm_id_vis not in ReviewService.ALLOWED_IDENTITY_VISIBILITIES:
                    raise ValueError(
                        f"{key} must be 'public', 'aggregates_only', or 'private'"
                    )
                payload[key] = norm_id_vis
            elif key == "share_identities":
                if value is None:
                    continue
                if isinstance(value, bool):
                    payload["share_identities"] = value
                elif isinstance(value, str) and value.strip().lower() in (
                    "yes",
                    "true",
                ):
                    payload["share_identities"] = True
                elif isinstance(value, str) and value.strip().lower() in (
                    "no",
                    "false",
                ):
                    payload["share_identities"] = False
                else:
                    raise ValueError(f"Invalid share_identities: {value}")
            else:
                payload[key] = ReviewService._validate_other(key, value)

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

    @staticmethod
    def _is_yes(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return isinstance(value, str) and value.strip().lower() in ("yes", "true")

    @staticmethod
    def _calculate_identity_summary(
        rows: List[Dict[str, Any]],
        min_group_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compute college-level identity totals for opted-in reviewers, suppressing any group below min_group_size."""
        threshold = (
            min_group_size
            if min_group_size is not None
            else get_min_reviews_for_identity_group()
        )
        boolean_counts = {
            "disabled": 0,
            "used_a11y_services": 0,
            "lgbtq": 0,
            "first_generation": 0,
        }
        disability_cat_counts: Dict[str, int] = {}
        age_counts: Dict[str, int] = {}
        race_counts: Dict[str, int] = {}

        for row in rows:
            legacy_opt_in = bool(row.get("share_identities"))
            dis_vis = row.get("disability_visibility")
            oth_vis = row.get("other_identities_visibility")
            include_disability = (
                dis_vis in ("public", "aggregates_only")
                if dis_vis is not None
                else legacy_opt_in
            )
            include_other = (
                oth_vis in ("public", "aggregates_only")
                if oth_vis is not None
                else legacy_opt_in
            )

            if include_disability:
                if ReviewService._is_yes(row.get("is_disabled")):
                    boolean_counts["disabled"] += 1
                if ReviewService._is_yes(row.get("use_a11y_services")):
                    boolean_counts["used_a11y_services"] += 1
                raw_cats = row.get("disability_categories")
                if isinstance(raw_cats, list):
                    for cat in raw_cats:
                        if cat in ReviewService.ALLOWED_DISABILITY_CATEGORIES:
                            disability_cat_counts[cat] = (
                                disability_cat_counts.get(cat, 0) + 1
                            )

            if include_other:
                if ReviewService._is_yes(row.get("is_lgbtq")):
                    boolean_counts["lgbtq"] += 1
                if ReviewService._is_yes(row.get("first_generation_student")):
                    boolean_counts["first_generation"] += 1

                age = row.get("age_category")
                if age in ReviewService.ALLOWED_AGE_CATEGORIES:
                    age_counts[age] = age_counts.get(age, 0) + 1

                race = row.get("race_ethnicity")
                if race in ReviewService.ALLOWED_RACE_ETHNICITIES:
                    race_counts[race] = race_counts.get(race, 0) + 1

        summary: Dict[str, Any] = {
            key: count for key, count in boolean_counts.items() if count >= threshold
        }
        gated_dc = {k: v for k, v in disability_cat_counts.items() if v >= threshold}
        if gated_dc:
            summary["disability_categories"] = gated_dc
        gated_ages = {k: v for k, v in age_counts.items() if v >= threshold}
        if gated_ages:
            summary["age_categories"] = gated_ages
        gated_races = {k: v for k, v in race_counts.items() if v >= threshold}
        if gated_races:
            summary["race_ethnicity"] = gated_races
        return summary
