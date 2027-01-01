"""Privacy thresholds, quasi-identifier coarsening, and batching settings."""

from datetime import datetime, timezone
import os
import re
from typing import Any, Dict, Optional

# Default privacy parameters (overridable via environment variables)
DEFAULT_MIN_REVIEWS_FOR_SCORES = 10
DEFAULT_MIN_REVIEWS_FOR_CATEGORY = 10
DEFAULT_MIN_REVIEWS_FOR_IDENTITY_GROUP = 30
DEFAULT_MIN_REVIEWS_FOR_ROLE = 5
DEFAULT_AGGREGATE_BATCH_SIZE = 5
DEFAULT_AGGREGATE_MAX_AGE_DAYS = 30

RARE_ROLES = {"Faculty", "Staff", "Other"}
COARSENED_ROLE_LABEL = "Campus Community Member"

_CANONICAL_RELATIONSHIPS: Dict[str, str] = {
    "current student": "Current student",
    "current_student": "Current student",
    "former student / alumni": "Former student / Alumni",
    "former_student": "Former student / Alumni",
    "alumni": "Former student / Alumni",
    "faculty": "Faculty",
    "staff": "Staff",
    "other": "Other",
}

_DATE_PREFIX_RE = re.compile(r"^(\d{4})-(\d{2})")


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value >= minimum else default
    except ValueError:
        return default


def get_min_reviews_for_scores() -> int:
    return _env_int("PRIVACY_MIN_REVIEWS_FOR_SCORES", DEFAULT_MIN_REVIEWS_FOR_SCORES)


def get_min_reviews_for_category() -> int:
    return _env_int(
        "PRIVACY_MIN_REVIEWS_FOR_CATEGORY", DEFAULT_MIN_REVIEWS_FOR_CATEGORY
    )


def get_min_reviews_for_identity_group() -> int:
    return _env_int(
        "PRIVACY_MIN_REVIEWS_FOR_IDENTITY_GROUP",
        DEFAULT_MIN_REVIEWS_FOR_IDENTITY_GROUP,
    )


def get_min_reviews_for_role() -> int:
    return _env_int("PRIVACY_MIN_REVIEWS_FOR_ROLE", DEFAULT_MIN_REVIEWS_FOR_ROLE)


def get_aggregate_batch_size() -> int:
    return _env_int("PRIVACY_AGGREGATE_BATCH_SIZE", DEFAULT_AGGREGATE_BATCH_SIZE)


def get_aggregate_max_age_days() -> int:
    return _env_int("PRIVACY_AGGREGATE_MAX_AGE_DAYS", DEFAULT_AGGREGATE_MAX_AGE_DAYS)


def get_privacy_config() -> Dict[str, int]:
    """Return active privacy thresholds so the frontend stays in sync with backend settings."""
    return {
        "min_reviews_for_scores": get_min_reviews_for_scores(),
        "min_reviews_for_category": get_min_reviews_for_category(),
        "min_reviews_for_identity_group": get_min_reviews_for_identity_group(),
        "min_reviews_for_role": get_min_reviews_for_role(),
        "aggregate_batch_size": get_aggregate_batch_size(),
        "aggregate_max_age_days": get_aggregate_max_age_days(),
    }


def coarsen_review_date(created_at: Any) -> str:
    """Reduce an ISO timestamp or YYYY-MM-DD date to YYYY-MM to avoid day-level correlation."""
    if not isinstance(created_at, str):
        return ""
    match = _DATE_PREFIX_RE.match(created_at.strip())
    if not match:
        return ""
    return f"{match.group(1)}-{match.group(2)}"


def coarsen_attendance_years(
    start_year: Any,
    end_year: Any,
    reference_year: Optional[int] = None,
) -> Optional[str]:
    """Convert exact attendance start/end years into a broad recency bucket."""
    parsed_start = _parse_year(start_year)
    parsed_end = _parse_year(end_year)
    if parsed_start is None and parsed_end is None:
        return None

    # A start year with no end year means currently attending / working there
    if parsed_start is not None and parsed_end is None:
        return "Current / within 2 years"

    assert parsed_end is not None
    current_year = (
        reference_year
        if reference_year is not None
        else datetime.now(timezone.utc).year
    )
    years_ago = current_year - parsed_end
    if years_ago <= 2:
        return "Current / within 2 years"
    if years_ago <= 5:
        return "3-5 years ago"
    return "5+ years ago"


def _parse_year(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    return year if 1900 <= year <= 2100 else None


def canonicalize_relationship(relationship: Any) -> Optional[str]:
    """Normalize relationship labels and snake_case aliases into canonical display strings."""
    if not isinstance(relationship, str):
        return None
    return _CANONICAL_RELATIONSHIPS.get(relationship.strip().lower())


def coarsen_relationship(
    relationship: Any,
    role_counts: Optional[Dict[str, int]] = None,
    min_role_count: Optional[int] = None,
) -> Optional[str]:
    """Bucket rare roles (Faculty, Staff, Other) when fewer than k reviews share that role."""
    canonical = canonicalize_relationship(relationship)
    if canonical is None:
        return None
    if canonical not in RARE_ROLES:
        return canonical

    threshold = (
        min_role_count if min_role_count is not None else get_min_reviews_for_role()
    )
    count = (role_counts or {}).get(canonical, 0)
    if count < threshold:
        return COARSENED_ROLE_LABEL
    return canonical
