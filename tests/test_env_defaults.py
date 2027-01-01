import pytest

from app.db import get_table_name
from app.privacy import get_privacy_config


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


def test_privacy_config_defaults_and_overrides(monkeypatch):
    for key in (
        "PRIVACY_MIN_REVIEWS_FOR_SCORES",
        "PRIVACY_MIN_REVIEWS_FOR_CATEGORY",
        "PRIVACY_MIN_REVIEWS_FOR_IDENTITY_GROUP",
        "PRIVACY_MIN_REVIEWS_FOR_ROLE",
        "PRIVACY_AGGREGATE_BATCH_SIZE",
        "PRIVACY_AGGREGATE_MAX_AGE_DAYS",
    ):
        monkeypatch.delenv(key, raising=False)

    assert get_privacy_config() == {
        "min_reviews_for_scores": 10,
        "min_reviews_for_category": 10,
        "min_reviews_for_identity_group": 10,
        "min_reviews_for_role": 5,
        "aggregate_batch_size": 5,
        "aggregate_max_age_days": 7,
    }

    monkeypatch.setenv("PRIVACY_MIN_REVIEWS_FOR_SCORES", "15")
    monkeypatch.setenv("PRIVACY_AGGREGATE_BATCH_SIZE", "invalid")
    cfg = get_privacy_config()
    assert cfg["min_reviews_for_scores"] == 15
    assert cfg["aggregate_batch_size"] == 5
