import pytest
from app.db import get_supabase, get_table_name
from app.models.review_model import ReviewModel
from app.models import review_model
from app.schemas.review_schema import ReviewRequest


def test_insert_success():
    supabase = get_supabase()
    reviews_table = get_table_name("reviews")

    college_slug = "test-college-avg"

    payload = {
        "college_slug": college_slug,
        "is_lgbtq": "yes",
        "lgbtq_identity": "gay, transgender",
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
    assert inserted.get("lgbtq_identity") == "gay, transgender"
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


def test_get_reviews_by_college_pagination_range_uses_start_and_limit(monkeypatch):
    """
    Unit test for ReviewModel pagination wiring.

    Uses a fake Supabase chain so we can verify the model sends the correct
    college filter and `.range(start, stop)` values without hitting the database.
    """

    class FakeQuery:
        def __init__(self):
            self.eq_args = {}
            self.range_args = None

        def select(self, *_args, **_kwargs):
            return self

        def eq(self, column, value):
            # Capture the filter call: `.eq("college_slug", criteria.college_slug)`.
            self.eq_args[column] = value
            return self

        def range(self, start, stop):
            # Capture pagination bounds for assertion.
            self.range_args = (start, stop)
            return self

        def execute(self):
            # Return minimal response-like data to satisfy the model.
            return type("Response", (), {"data": [{"id": "r1"}]})()

    class FakeSupabase:
        def __init__(self):
            # Hold query object so assertions can inspect recorded calls.
            self.query = FakeQuery()

        def table(self, _name):
            # Mimic Supabase table access with our fake query chain.
            return self.query

    fake_supabase = FakeSupabase()
    # Monkeypatch the model module's get_supabase() to force fake client usage.
    monkeypatch.setattr(review_model, "get_supabase", lambda: fake_supabase)

    criteria = ReviewRequest(college_slug="state-university", page=3, limit=3)
    result = ReviewModel().get_reviews_by_college(criteria)

    # Verify pagination wired correctly.
    assert fake_supabase.query.eq_args == {
        "college_slug": "state-university",
        "rejected": False,
        "visibility": "public",
    }
    # page=3, limit=3 -> start=(3*3)-3=6, stop=6+3-1=8
    assert fake_supabase.query.range_args == (6, 8)
    assert result == [{"id": "r1"}]


def test_get_num_reviews_filters_by_slug_and_returns_count(monkeypatch):
    class FakeQuery:
        def __init__(self):
            self.select_args = None
            self.select_kwargs = None
            self.eq_args = {}
            self.neq_args = {}

        def select(self, *args, **kwargs):
            self.select_args = args
            self.select_kwargs = kwargs
            return self

        def eq(self, column, value):
            self.eq_args[column] = value
            return self

        def neq(self, column, value):
            self.neq_args[column] = value
            return self

        def execute(self):
            return type("Response", (), {"count": 7})()

    class FakeSupabase:
        def __init__(self):
            self.table_name = None
            self.query = FakeQuery()

        def table(self, name):
            self.table_name = name
            return self.query

    fake_supabase = FakeSupabase()
    monkeypatch.setattr(review_model, "get_supabase", lambda: fake_supabase)

    result = ReviewModel().get_num_reviews("state-university")

    assert fake_supabase.table_name == get_table_name("reviews")
    assert fake_supabase.query.select_args == ("id",)
    assert fake_supabase.query.select_kwargs == {"count": "exact", "head": True}
    assert fake_supabase.query.eq_args == {
        "college_slug": "state-university",
        "rejected": False,
    }
    assert fake_supabase.query.neq_args == {"visibility": "withdrawn"}
    assert result == 7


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
