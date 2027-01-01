from datetime import datetime, timedelta, timezone
import pytest

from app.models import college_model, review_model
from app.privacy import (
    COARSENED_ROLE_LABEL,
    coarsen_attendance_years,
    coarsen_relationship,
    coarsen_review_date,
    get_privacy_config,
)
from app.schemas.college_schema import FilterCollegesRequest
from app.schemas.review_schema import ReviewAnswers, ReviewRequest
from app.services.college_service import CollegeService
from app.services.email_service import EmailService
from app.services.review_service import ReviewService
from app.models.email_model import EmailModel


def test_coarsen_review_date():
    assert coarsen_review_date("2026-04-19T14:22:00+00:00") == "2026-04"
    assert coarsen_review_date("2026-04-19") == "2026-04"
    assert coarsen_review_date("invalid") == ""
    assert coarsen_review_date(None) == ""


def test_coarsen_attendance_years():
    assert coarsen_attendance_years(2024, None, reference_year=2026) == (
        "Current / within 2 years"
    )
    assert coarsen_attendance_years(2021, 2025, reference_year=2026) == (
        "Current / within 2 years"
    )
    assert coarsen_attendance_years(2018, 2022, reference_year=2026) == "3-5 years ago"
    assert coarsen_attendance_years(2014, 2018, reference_year=2026) == "5+ years ago"
    assert coarsen_attendance_years(None, None, reference_year=2026) is None


def test_coarsen_relationship_buckets_rare_roles():
    counts = {"Current student": 2, "Faculty": 3, "Staff": 5}
    assert coarsen_relationship("Current student", counts, min_role_count=5) == (
        "Current student"
    )
    assert coarsen_relationship("Faculty", counts, min_role_count=5) == (
        COARSENED_ROLE_LABEL
    )
    assert coarsen_relationship("Staff", counts, min_role_count=5) == "Staff"
    assert coarsen_relationship("other", counts, min_role_count=5) == (
        COARSENED_ROLE_LABEL
    )


def test_reviews_hidden_below_k_threshold_or_without_batch_timestamp(monkeypatch):
    # Below k=10
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {
            "slug": slug,
            "num_reviews": 9,
            "last_aggregated_at": "2026-04-15T00:00:00+00:00",
        },
    )
    assert (
        ReviewService.get_reviews_by_college(ReviewRequest(college_slug="small")) == []
    )

    # At k=10 but never batch-aggregated yet
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {
            "slug": slug,
            "num_reviews": 10,
            "last_aggregated_at": None,
        },
    )
    assert (
        ReviewService.get_reviews_by_college(ReviewRequest(college_slug="small")) == []
    )


def test_public_reviews_enforce_batch_cutoff_and_hide_ratings_and_identities(
    monkeypatch,
):
    captured_cutoff = {}
    cutoff = "2026-04-15T12:00:00+00:00"
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {
            "slug": slug,
            "num_reviews": 15,
            "last_aggregated_at": cutoff,
        },
    )

    def fake_get_reviews(self, criteria, published_before=None):
        captured_cutoff["reviews"] = published_before
        return [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "college_slug": "uw-seattle",
                "created_at": "2026-04-15T10:00:00+00:00",
                "relationship_to_university": "Faculty",
                "attendance_years_start": 2020,
                "attendance_years_end": 2022,
                "race_ethnicity": "Asian",
                "share_identities": True,
                "accessibility_rating": 4,
                "safety_rating": 5,
                "inclusivity_rating": 3,
                "category_ratings": {"disability_services": 5},
                "experience_text": "Helpful DRS office.",
                "show_experience": True,
            }
        ]

    def fake_role_counts(self, slug, published_before=None):
        captured_cutoff["roles"] = published_before
        return {"Faculty": 2}

    monkeypatch.setattr(
        review_model.ReviewModel, "get_reviews_by_college", fake_get_reviews
    )
    monkeypatch.setattr(review_model.ReviewModel, "get_role_counts", fake_role_counts)

    res = ReviewService.get_reviews_by_college(ReviewRequest(college_slug="uw-seattle"))
    assert captured_cutoff == {"reviews": cutoff, "roles": cutoff}
    assert len(res) == 1
    review = res[0]
    assert review["review_date"] == "2026-04"
    assert review["attendance_start_year"] is None
    assert review["attendance_end_year"] is None
    assert review["attendance_recency"] is not None
    assert review["relationship_to_university"] == COARSENED_ROLE_LABEL
    # Individual ratings & identities are NEVER exposed on public review cards
    assert review["ratings"] == {
        "a11y_overall": None,
        "safety_overall": None,
        "inclusivity_overall": None,
    }
    assert review["category_ratings"] is None
    assert review["reviewer_context"] is None
    assert review["identities"] == []
    assert review["experience_text"] == "Helpful DRS office."


def test_college_level_identity_totals_require_opt_in_and_min_10_per_group():
    rows = []
    # 12 opted-in disabled reviewers, 10 LGBTQ+, 9 first-gen (below threshold!), 3 not opted in
    for i in range(12):
        rows.append(
            {
                "share_identities": True,
                "is_disabled": "yes",
                "is_lgbtq": "yes" if i < 10 else "no",
                "first_generation_student": "yes" if i < 9 else "no",
                "age_category": "18-25" if i < 11 else "26-35",
                "race_ethnicity": "Asian" if i < 10 else "White",
            }
        )
    for _ in range(5):
        rows.append(
            {
                "share_identities": False,
                "is_disabled": "yes",
                "first_generation_student": "yes",
            }
        )

    summary = ReviewService._calculate_identity_summary(rows, min_group_size=10)
    assert summary == {
        "disabled": 12,
        "lgbtq": 10,
        "age_categories": {"18-25": 11},
        "race_ethnicity": {"Asian": 10},
    }
    assert "first_generation" not in summary


def test_college_scores_and_identity_summary_gated_below_k():
    sub_k = CollegeService._format_college(
        {
            "slug": "tiny",
            "name": "Tiny College",
            "a11y_overall": 4.5,
            "safety_overall": 4.0,
            "inclusivity_overall": 4.2,
            "num_reviews": 9,
            "category_rating_averages": {
                "disability_services": {"average": 4.5, "count": 9}
            },
            "identity_summary": {"disabled": 10},
        }
    )
    assert sub_k["scores_unlocked"] is False
    assert sub_k["min_reviews_required"] == 10
    assert sub_k["ratings"] == {
        "a11y_overall": None,
        "safety_overall": None,
        "inclusivity_overall": None,
    }
    assert sub_k["category_rating_averages"] is None
    assert sub_k["identity_summary"] is None

    unlocked = CollegeService._format_college(
        {
            "slug": "big",
            "name": "Big College",
            "a11y_overall": 4.5,
            "safety_overall": 4.0,
            "inclusivity_overall": 4.2,
            "num_reviews": 40,
            "category_rating_averages": {
                "disability_services": {"average": 4.5, "count": 10},
                "transportation": {"average": 3.0, "count": 4},
            },
            "identity_summary": {
                "disabled": 32,
                "lgbtq": 29,
                "age_categories": {"18-25": 30, "50+": 2},
            },
        }
    )
    assert unlocked["scores_unlocked"] is True
    assert unlocked["ratings"]["a11y_overall"] == 4.5
    assert unlocked["category_rating_averages"] == {
        "disability_services": {"average": 4.5, "count": 10}
    }
    assert unlocked["identity_summary"] == {
        "disabled": 32,
        "age_categories": {"18-25": 30},
    }


def test_batched_aggregate_refresh_uses_atomic_increment_and_triggers_at_m_or_weekly(
    monkeypatch,
):
    refreshes = []
    monkeypatch.setattr(
        ReviewService,
        "refresh_college_scores",
        staticmethod(
            lambda slug, consumed_pending=None: refreshes.append(
                (slug, consumed_pending)
            )
        ),
    )

    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

    # 1. Atomic increment returns 4 (< m=5), recent last_aggregated_at -> deferred
    monkeypatch.setattr(
        college_model.CollegeModel,
        "increment_pending_updates",
        lambda self, slug: {
            "pending_review_updates": 4,
            "last_aggregated_at": recent,
        },
    )
    assert ReviewService.record_college_review_change("uw") is False
    assert refreshes == []

    # 2. Atomic increment returns 5 (== m=5) -> refreshes immediately
    monkeypatch.setattr(
        college_model.CollegeModel,
        "increment_pending_updates",
        lambda self, slug: {
            "pending_review_updates": 5,
            "last_aggregated_at": recent,
        },
    )
    assert ReviewService.record_college_review_change("uw") is True
    assert refreshes == [("uw", 5)]

    # 3. Atomic increment returns 1, but last_aggregated_at is 8 days ago -> refreshes immediately
    stale = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    monkeypatch.setattr(
        college_model.CollegeModel,
        "increment_pending_updates",
        lambda self, slug: {
            "pending_review_updates": 1,
            "last_aggregated_at": stale,
        },
    )
    assert ReviewService.record_college_review_change("uw") is True
    assert refreshes == [("uw", 5), ("uw", 1)]


def test_published_num_reviews_uses_batched_college_count_and_is_k_gated(monkeypatch):
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {"slug": slug, "num_reviews": 9},
    )
    assert ReviewService.get_published_num_reviews("uw") == 0

    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {"slug": slug, "num_reviews": 10},
    )
    assert ReviewService.get_published_num_reviews("uw") == 10


def test_refresh_college_scores_uses_consistent_snapshot_and_consumed_pending(
    monkeypatch,
):
    captured = {}

    def fake_get_ratings_rows(self, slug, created_before=None):
        captured["created_before"] = created_before
        return [
            {
                "accessibility_rating": 4,
                "safety_rating": 5,
                "inclusivity_rating": 4,
            }
            for _ in range(10)
        ]

    def fake_apply_score_refresh(self, slug, data, consumed_pending):
        captured["slug"] = slug
        captured["data"] = data
        captured["consumed_pending"] = consumed_pending
        return {"slug": slug, "pending_review_updates": 0}

    monkeypatch.setattr(
        review_model.ReviewModel, "get_ratings_rows", fake_get_ratings_rows
    )
    monkeypatch.setattr(
        college_model.CollegeModel, "apply_score_refresh", fake_apply_score_refresh
    )

    ReviewService.refresh_college_scores("uw", consumed_pending=5)

    assert captured["slug"] == "uw"
    assert captured["consumed_pending"] == 5
    assert captured["created_before"] is not None
    # Exact same snapshot timestamp is used for querying reviews and saved as last_aggregated_at
    assert captured["data"]["last_aggregated_at"] == captured["created_before"]
    assert captured["data"]["num_reviews"] == 10
    assert captured["data"]["a11y_overall"] == 4.0


def test_list_valued_identity_text_requires_moderation(monkeypatch):
    cutoff = "2026-04-15T12:00:00+00:00"
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {
            "slug": slug,
            "num_reviews": 15,
            "last_aggregated_at": cutoff,
        },
    )
    monkeypatch.setattr(
        review_model.ReviewModel,
        "get_role_counts",
        lambda self, slug, published_before=None: {},
    )
    monkeypatch.setattr(
        review_model.ReviewModel,
        "get_reviews_by_college",
        lambda self, criteria, published_before=None: [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "college_slug": "uw-seattle",
                "created_at": "2026-04-15T10:00:00+00:00",
                "disability_visibility": "public",
                "other_identities_visibility": "public",
                "disability_identity": ["Unmoderated list detail"],
                "lgbtq_identity": ["Unmoderated lgbtq list"],
                "race_ethnicity_text": ["Unmoderated race list"],
                "show_identity_text": False,
            },
            {
                "id": "22222222-2222-2222-2222-222222222222",
                "college_slug": "uw-seattle",
                "created_at": "2026-04-15T10:00:00+00:00",
                "disability_visibility": "public",
                "other_identities_visibility": "public",
                "disability_identity": ["Approved detail"],
                "show_identity_text": True,
            },
        ],
    )

    res = ReviewService.get_reviews_by_college(ReviewRequest(college_slug="uw-seattle"))
    assert res[0]["reviewer_context"] is None
    assert res[1]["reviewer_context"]["disability_identity"] == "Approved detail"


def test_sanitize_visibility_and_share_identities():
    payload = ReviewService._sanitize_review_data(
        ReviewAnswers(
            answers={
                "college_slug": "uw-seattle",
                "visibility": "aggregates_only",
                "share_identities": "yes",
            }
        )
    )
    assert payload["visibility"] == "aggregates_only"
    assert payload["share_identities"] is True

    with pytest.raises(ValueError, match="visibility"):
        ReviewService._sanitize_review_data(
            ReviewAnswers(answers={"college_slug": "uw", "visibility": "withdrawn"})
        )


def test_update_my_review_queues_refresh_on_withdrawn_or_share_identities_change(
    monkeypatch,
):
    queued = []
    monkeypatch.setattr(
        ReviewService,
        "record_college_review_change",
        staticmethod(lambda slug, force=False: queued.append(slug) or False),
    )
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_colleges_by_slugs",
        lambda self, slugs: [{"slug": "uw", "name": "UW"}],
    )

    existing = {
        "id": "11111111-1111-1111-1111-111111111111",
        "college_slug": "uw",
        "created_at": "2026-04-15T10:00:00+00:00",
        "visibility": "public",
        "share_identities": False,
    }
    monkeypatch.setattr(
        review_model.ReviewModel,
        "get_review_by_id_for_user",
        lambda self, rid, uid: existing,
    )
    monkeypatch.setattr(
        review_model.ReviewModel,
        "update_review_for_user",
        lambda self, rid, uid, changes: {**existing, **changes},
    )

    # public -> aggregates_only: does NOT need aggregate refresh
    res1 = ReviewService.update_my_review(
        "user-1", existing["id"], visibility="aggregates_only"
    )
    assert res1["visibility"] == "aggregates_only"
    assert queued == []

    # share_identities False -> True: DOES queue aggregate refresh for identity totals
    res2 = ReviewService.update_my_review(
        "user-1", existing["id"], share_identities=True
    )
    assert res2["share_identities"] is True
    assert queued == ["uw"]

    # public -> withdrawn: DOES queue aggregate refresh
    res3 = ReviewService.update_my_review(
        "user-1", existing["id"], visibility="withdrawn"
    )
    assert res3["visibility"] == "withdrawn"
    assert queued == ["uw", "uw"]


def test_email_service_forwards_target_college(monkeypatch):
    captured = {}

    monkeypatch.setattr(EmailModel, "email_exists", lambda self, email: False)

    def fake_insert(self, email, target_college=None):
        captured["email"] = email
        captured["target_college"] = target_college
        return {"message": "Email inserted successfully"}

    monkeypatch.setattr(EmailModel, "insert_email", fake_insert)

    EmailService.add_email("student@example.edu", target_college="  UCLA  ")
    assert captured == {"email": "student@example.edu", "target_college": "UCLA"}


def test_privacy_config_structure():
    cfg = get_privacy_config()
    assert cfg["min_reviews_for_scores"] >= 1
    assert cfg["min_reviews_for_identity_group"] >= 1
    assert cfg["aggregate_batch_size"] >= 1


def test_split_disability_and_other_identities_visibility_on_public_reviews(
    monkeypatch,
):
    cutoff = "2026-04-15T12:00:00+00:00"
    monkeypatch.setattr(
        college_model.CollegeModel,
        "get_college_by_slug",
        lambda self, slug: {
            "slug": slug,
            "num_reviews": 15,
            "last_aggregated_at": cutoff,
        },
    )
    monkeypatch.setattr(
        review_model.ReviewModel,
        "get_role_counts",
        lambda self, slug, published_before=None: {},
    )
    monkeypatch.setattr(
        review_model.ReviewModel,
        "get_reviews_by_college",
        lambda self, criteria, published_before=None: [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "college_slug": "uw-seattle",
                "created_at": "2026-04-15T10:00:00+00:00",
                "is_disabled": "yes",
                "disability_categories": ["Visual Impairment", "Invalid Cat"],
                "disability_visibility": "public",
                "race_ethnicity": "Asian",
                "is_lgbtq": "yes",
                "other_identities_visibility": "aggregates_only",
            }
        ],
    )

    res = ReviewService.get_reviews_by_college(ReviewRequest(college_slug="uw-seattle"))
    ctx = res[0]["reviewer_context"]
    # Disability answers opted into individual public review -> shown (and allowlisted)
    assert ctx["is_disabled"] == "yes"
    assert ctx["disability_categories"] == ["Visual Impairment"]
    # Other identities set to aggregates_only -> NOT shown on individual review card
    assert "race_ethnicity" not in ctx
    assert "is_lgbtq" not in ctx


def test_sanitize_disability_categories_and_split_visibility():
    payload = ReviewService._sanitize_review_data(
        ReviewAnswers(
            answers={
                "college_slug": "uw-seattle",
                "disability_categories": ["Visual Impairment", "Hearing Impairment"],
                "disability_visibility": "public",
                "other_identities_visibility": "aggregates_only",
            }
        )
    )
    assert payload["disability_categories"] == [
        "Visual Impairment",
        "Hearing Impairment",
    ]
    assert payload["disability_visibility"] == "public"
    assert payload["other_identities_visibility"] == "aggregates_only"

    with pytest.raises(ValueError, match="Invalid disability category"):
        ReviewService._sanitize_review_data(
            ReviewAnswers(
                answers={
                    "college_slug": "uw-seattle",
                    "disability_categories": ["Made Up"],
                }
            )
        )


def test_college_responses_leave_out_internal_counters(monkeypatch):
    """The counters show when each review changed, which would defeat batching."""
    row = {
        "slug": "uw",
        "name": "UW",
        "num_reviews": 12,
        "pending_review_updates": 3,
        "last_aggregated_at": "2027-01-01T08:00:00+00:00",
        "a_future_column": "private until listed",
    }
    model = college_model.CollegeModel
    monkeypatch.setattr(model, "filter_colleges", lambda self, c: [dict(row)])
    monkeypatch.setattr(model, "search_colleges", lambda self, q, n: [dict(row)])
    monkeypatch.setattr(model, "get_colleges_by_slugs", lambda self, s: [dict(row)])
    monkeypatch.setattr(model, "get_college_by_slug", lambda self, s: dict(row))
    monkeypatch.setattr(review_model.ReviewModel, "get_ratings_rows", lambda *a: [])
    monkeypatch.setattr(CollegeService, "_get_sources", staticmethod(lambda slug: {}))

    for college in [
        CollegeService.filter_colleges(FilterCollegesRequest())[0],
        CollegeService.search_colleges("uw")[0],
        CollegeService.compare_colleges(["uw"])[0],
        CollegeService.get_college_by_slug("uw"),
    ]:
        assert college["name"] == "UW"
        assert college["num_reviews"] == 12
        assert not {
            "pending_review_updates",
            "last_aggregated_at",
            "a_future_column",
        } & set(college)


def _sanitize(**answers):
    return ReviewService._sanitize_review_data(
        ReviewAnswers.model_construct(answers={"college_slug": "uw", **answers})
    )


@pytest.mark.parametrize("column", sorted(ReviewService.LEGACY_RATING_COLUMNS))
@pytest.mark.parametrize("value", [0, 6, 1000, -1, True, "high", float("nan")])
def test_older_ratings_must_be_1_to_5(column, value):
    with pytest.raises(ValueError, match=column):
        _sanitize(**{column: value})
    assert _sanitize(**{column: 4})[column] == 4


@pytest.mark.parametrize("column,limit", sorted(ReviewService.TEXT_LIMITS.items()))
def test_written_answers_are_text_with_a_limit(column, limit):
    assert _sanitize(**{column: "a" * limit})[column] == "a" * limit
    with pytest.raises(ValueError, match="too long"):
        _sanitize(**{column: "a" * (limit + 1)})
    with pytest.raises(ValueError, match="must be text"):
        _sanitize(**{column: ["unmoderated"]})


def test_other_answers_stay_small():
    assert _sanitize(poc_identity=["Asian"])["poc_identity"] == ["Asian"]
    for value in ["a" * 201, ["a" * 201], ["a"] * 51, {"a": 1}]:
        with pytest.raises(ValueError, match="poc_identity"):
            _sanitize(poc_identity=value)
