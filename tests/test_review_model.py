import pytest
from app.db import get_supabase, get_table_name
from app.models.review_model import ReviewModel


def test_insert_success():
    supabase = get_supabase()
    reviews_table = get_table_name("reviews")

    college_slug = "test-college-avg"

    payload = {
        "college_slug": college_slug,
        "is_lgbtq": "yes",
        "lgbtq_identity": ["gay", "transgender"],
        "campus_safety": 4,
        "peer_inclusivity": 4,
        "institution_inclusivity": 3,
        "share_challenges": "Sample text of the challenges a student might face on campus.",
    }

    # Ensure clean slate for this slug
    supabase.table(reviews_table).delete().eq("college_slug", college_slug).execute()

    inserted = ReviewModel().insert_review(payload)
    assert "id" in inserted
    assert inserted.get("college_slug") == college_slug
    assert inserted.get("is_lgbtq") == "yes"
    assert inserted.get("lgbtq_identity") == ["gay", "transgender"]
    assert inserted.get("campus_safety") == 4
    assert inserted.get("peer_inclusivity") == 4
    assert inserted.get("institution_inclusivity") == 3
    assert (
        inserted.get("share_challenges")
        == "Sample text of the challenges a student might face on campus."
    )

    # Cleanup
    supabase.table(reviews_table).delete().eq("college_slug", college_slug).execute()


def test_insert_review_and_avg_ratings():
    supabase = get_supabase()
    reviews_table = get_table_name("reviews")

    college_slug = "test-college-avg"

    payload = {
        "college_slug": college_slug,
        "campus_safety": 4,
        "peer_inclusivity": 4,
        "institution_inclusivity": 3,
        "student_language": 5,
        "staff_language": 4,
        "disability_community_access": 3,
        "accommodations_reliability": 4,
        "campus_accessibility": 5,
    }

    # Ensure clean slate for this slug
    supabase.table(reviews_table).delete().eq("college_slug", college_slug).execute()

    inserted = ReviewModel().insert_review(payload)
    assert inserted.get("college_slug") == college_slug

    rows = ReviewModel().get_ratings_rows(college_slug)
    assert isinstance(rows, list)
    assert rows

    # Cleanup
    supabase.table(reviews_table).delete().eq("college_slug", college_slug).execute()


def test_insert_review_fails_for_non_existent_user():
    supabase = get_supabase()
    reviews_table = get_table_name("reviews")
    college_slug = "test-fail-user"

    # Ensure clean slate/no leftover data from previous attempts
    supabase.table(reviews_table).delete().eq("college_slug", college_slug).execute()

    # A UUID that definitely doesn't exist as a UID in our auth table
    fake_user_id = "00000000-0000-0000-0000-000000000000"

    payload = {
        "college_slug": college_slug,
        "campus_safety": 5,
        "user_id": fake_user_id,
    }

    # Expect the database to block the insert
    with pytest.raises(Exception) as excinfo:
        ReviewModel().insert_review(payload)

    # Make sure it failed for the RIGHT reason (Foreign Key)

    assert "violates foreign key constraint" in str(excinfo.value).lower()

    # Note: No final cleanup needed here because 'inserted' never happened!
