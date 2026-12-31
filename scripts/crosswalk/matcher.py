"""
Offline entity-resolution and crosswalk utilities for aligning CollegeScore
institutions (anchored on IPEDS UNITID) with external datasets such as CeDaR
or DOE Clery Act campus files.

Zero external dependencies beyond the Python standard library.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable, List, Optional, Sequence
from urllib.parse import urlparse

# Common boilerplate words stripped when comparing institution names
_STOP_WORDS = {
    "the",
    "of",
    "at",
    "in",
    "and",
    "&",
    "campus",
    "main",
    "university",
    "college",
    "institute",
    "school",
}

_ABBREV_MAP = {
    "st": "saint",
    "mt": "mount",
    "ft": "fort",
    "univ": "university",
    "tech": "technology",
    "cal": "california",
}


@dataclass(frozen=True)
class CanonicalCollege:
    """Canonical institution record from IPEDS / College Scorecard."""

    ipeds_unitid: str
    slug: str
    name: str
    city: str
    state: str
    opeid: Optional[str] = None
    website_url: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None


@dataclass(frozen=True)
class ExternalRecord:
    """Record from an external dataset (e.g., CeDaR or DOE Clery CSV)."""

    external_id: str
    name: str
    state: Optional[str] = None
    city: Optional[str] = None
    website_url: Optional[str] = None
    ipeds_unitid: Optional[str] = None
    opeid: Optional[str] = None


@dataclass(frozen=True)
class CrosswalkMatch:
    """Scored alignment between a CanonicalCollege and an ExternalRecord."""

    ipeds_unitid: str
    college_slug: str
    college_name: str
    external_id: str
    external_name: str
    match_score: float
    match_method: str
    status: str  # "auto_accepted" | "needs_review" | "unmatched"


def normalize_domain(url: Optional[str]) -> str:
    """Extract normalized root/host domain (e.g., 'https://www.washington.edu/drs' -> 'washington.edu')."""
    if not url or not url.strip():
        return ""
    raw = url.strip().lower()
    if "://" not in raw:
        raw = f"https://{raw}"
    host = urlparse(raw).netloc.split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def root_domain(host: str) -> str:
    """Return registrable-style 2-label domain (e.g., 'spokane.wsu.edu' -> 'wsu.edu')."""
    if not host:
        return ""
    parts = [p for p in host.split(".") if p]
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def normalize_name(name: Optional[str]) -> str:
    """Normalize institution name for robust comparison."""
    if not name:
        return ""
    cleaned = name.lower()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    tokens = [_ABBREV_MAP.get(t, t) for t in cleaned.split()]
    return " ".join(tokens)


def core_tokens(name: Optional[str]) -> set[str]:
    """Return distinctive tokens after stripping generic institution boilerplate."""
    norm = normalize_name(name)
    return {t for t in norm.split() if t and t not in _STOP_WORDS}


def normalize_opeid6(opeid: Optional[str]) -> str:
    """Normalize 8-digit OPEID to its 6-digit institution prefix."""
    if not opeid:
        return ""
    digits = re.sub(r"\D", "", str(opeid))
    if len(digits) >= 6:
        return digits[:6].zfill(6)
    return ""


def score_candidate(
    college: CanonicalCollege, ext: ExternalRecord
) -> tuple[float, str]:
    """
    Score how likely `ext` refers to `college`.
    Returns (score in [0.0, 1.0], match_method).
    """
    # 1. Exact IPEDS UNITID match
    if ext.ipeds_unitid and college.ipeds_unitid:
        if ext.ipeds_unitid.strip() == college.ipeds_unitid.strip():
            return 1.0, "exact_unitid"

    # Reject obvious cross-state mismatches when both states are known
    if (
        ext.state
        and college.state
        and ext.state.strip().upper() != college.state.strip().upper()
    ):
        return 0.0, "state_mismatch"

    # 2. Compute name similarity, city, and domain signals
    c_norm = normalize_name(college.name)
    e_norm = normalize_name(ext.name)
    seq_ratio = SequenceMatcher(None, c_norm, e_norm).ratio()

    c_toks = core_tokens(college.name)
    e_toks = core_tokens(ext.name)
    jaccard = len(c_toks & e_toks) / len(c_toks | e_toks) if (c_toks or e_toks) else 0.0
    name_score = 0.55 * seq_ratio + 0.45 * jaccard

    same_city = bool(
        college.city
        and ext.city
        and college.city.strip().lower() == ext.city.strip().lower()
    )
    city_mismatch = bool(
        college.city
        and ext.city
        and college.city.strip().lower() != ext.city.strip().lower()
    )

    c_host = normalize_domain(college.website_url)
    e_host = normalize_domain(ext.website_url)
    if c_host and e_host and c_host == e_host:
        # Branch campuses can share the main campus domain; never auto-accept on city mismatch
        # and require either matching city or solid name overlap.
        if not city_mismatch and (same_city or name_score >= 0.60):
            return 0.96, "exact_domain_and_state"
        return round(min(0.84, max(0.70, name_score + 0.15)), 4), "shared_domain"

    # Boost if 6-digit OPEID matches (same university system/branch)
    c_ope6 = normalize_opeid6(college.opeid)
    e_ope6 = normalize_opeid6(ext.opeid)
    same_ope6 = bool(c_ope6 and e_ope6 and c_ope6 == e_ope6)

    # Boost if root domain matches (e.g., spokane.wsu.edu vs wsu.edu)
    same_root_domain = bool(
        c_host and e_host and root_domain(c_host) == root_domain(e_host)
    )

    if same_ope6:
        # Branch campuses share OPEID6; require city or strong name match to auto-accept
        bonus = 0.15 if same_city else 0.05
        return round(min(0.95, name_score + bonus), 4), "opeid6_and_name"

    if same_root_domain:
        # Different subdomain on same root domain (often branch campus) -> cap below auto-accept unless city matches
        score = min(0.94 if same_city else 0.84, name_score + 0.15)
        return round(score, 4), "root_domain_and_name"

    if same_city and name_score >= 0.75:
        return round(min(0.93, name_score + 0.08), 4), "city_and_name"

    return round(name_score, 4), "fuzzy_name"


def build_crosswalk(
    colleges: Sequence[CanonicalCollege],
    external_records: Sequence[ExternalRecord],
    auto_accept_threshold: float = 0.90,
    review_threshold: float = 0.65,
    ambiguity_margin: float = 0.05,
) -> List[CrosswalkMatch]:
    """
    Match each external record to the best canonical college.

    Flags a match as `needs_review` if:
    - score is between `review_threshold` and `auto_accept_threshold`, OR
    - the runner-up candidate is within `ambiguity_margin` (common for branch campuses).
    """
    matches: List[CrosswalkMatch] = []

    for ext in external_records:
        scored = []
        for college in colleges:
            score, method = score_candidate(college, ext)
            if score > 0:
                scored.append((score, method, college))

        scored.sort(key=lambda item: item[0], reverse=True)

        if not scored or scored[0][0] < review_threshold:
            matches.append(
                CrosswalkMatch(
                    ipeds_unitid="",
                    college_slug="",
                    college_name="",
                    external_id=ext.external_id,
                    external_name=ext.name,
                    match_score=scored[0][0] if scored else 0.0,
                    match_method=scored[0][1] if scored else "none",
                    status="unmatched",
                )
            )
            continue

        best_score, best_method, best_college = scored[0]
        is_ambiguous = (
            len(scored) > 1
            and best_method != "exact_unitid"
            and (best_score - scored[1][0]) < ambiguity_margin
        )

        if best_score >= auto_accept_threshold and not is_ambiguous:
            status = "auto_accepted"
        else:
            status = "needs_review"

        matches.append(
            CrosswalkMatch(
                ipeds_unitid=best_college.ipeds_unitid,
                college_slug=best_college.slug,
                college_name=best_college.name,
                external_id=ext.external_id,
                external_name=ext.name,
                match_score=best_score,
                match_method=best_method,
                status=status,
            )
        )

    return matches


def write_crosswalk_csv(matches: Iterable[CrosswalkMatch], output_path: Path) -> None:
    """Write crosswalk matches to a reviewable CSV file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "status",
        "match_score",
        "match_method",
        "ipeds_unitid",
        "college_slug",
        "college_name",
        "external_id",
        "external_name",
    ]
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for m in matches:
            writer.writerow(
                {
                    "status": m.status,
                    "match_score": f"{m.match_score:.4f}",
                    "match_method": m.match_method,
                    "ipeds_unitid": m.ipeds_unitid,
                    "college_slug": m.college_slug,
                    "college_name": m.college_name,
                    "external_id": m.external_id,
                    "external_name": m.external_name,
                }
            )
