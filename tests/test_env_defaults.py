import pytest

from app.db import get_table_name
from app.services.review_service import ReviewService


def _set_env(monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, "test_reviews"),
        ("", "test_reviews"),
        ("typo", "test_reviews"),
        ("true", "test_reviews"),
        ("false", "reviews"),
        ("False", "reviews"),
    ],
)
def test_real_tables_are_used_only_when_explicitly_requested(
    monkeypatch, value, expected
):
    monkeypatch.delenv("TEST_TABLE_PREFIX", raising=False)
    _set_env(monkeypatch, "USE_TEST_TABLES", value)
    assert get_table_name("reviews") == expected


@pytest.mark.parametrize(
    "use_test_tables, expose, expected",
    [
        (None, None, True),
        ("true", None, True),
        ("false", None, False),
        ("false", "", False),
        ("false", "typo", False),
        ("false", "true", True),
        ("true", "false", False),
    ],
)
def test_identities_default_to_hidden_for_real_reviews(
    monkeypatch, use_test_tables, expose, expected
):
    _set_env(monkeypatch, "USE_TEST_TABLES", use_test_tables)
    _set_env(monkeypatch, "EXPOSE_REVIEW_IDENTITIES", expose)
    assert ReviewService._should_include_identities() is expected
