import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Tuple

from app.db import using_test_tables
from app.models.college_access_model import CollegeAccessModel
from app.models.college_model import CollegeModel
from app.privacy import (
    get_min_reviews_for_category,
    get_min_reviews_for_identity_group,
    get_min_reviews_for_scores,
)
from app.schemas.college_schema import FilterCollegesRequest

logger = logging.getLogger(__name__)

# In-memory cache for state_trans_safety (only ~51 states, rarely changes)
_TRANS_SAFETY_CACHE: Dict[Tuple[bool, str], Tuple[float, Dict[str, Any]]] = {}
_TRANS_SAFETY_TTL_SECONDS = 3600.0

# Every college field the API may return. A new database column stays private until it
# is added here. Never add pending_review_updates or last_aggregated_at: they show when
# each review changed, which defeats the batched score refreshes.
PUBLIC_COLLEGE_FIELDS = {
    "id",
    "slug",
    "name",
    "city",
    "state",
    "university_type",
    "brand_color",
    "inst_url",
    "cedar_url",
    "accessibility_info",
    "university_summary",
    "frequent_words",
    "dcc",
    # Kinds of college, from College Scorecard
    "aanapii",
    "annhi",
    "hbcu",
    "his",
    "nanti",
    "pbi",
    "tribal",
    "men_only",
    "women_only",
    # Public identifiers, from federal data
    "ipeds_unitid",
    "opeid",
    "cbsa_code",
    "county_fips",
    "place_fips",
    # Review totals, which _format_college hides below the privacy thresholds
    "num_reviews",
    "ratings",
    "a11y_overall",
    "safety_overall",
    "inclusivity_overall",
    "category_rating_averages",
    "identity_summary",
    "scores_unlocked",
    "min_reviews_required",
    "min_reviews_for_identity_group",
}


class CollegeService:
    """Business logic for college-related data"""

    @staticmethod
    def filter_colleges(criteria: FilterCollegesRequest):
        """
        Returns colleges that match the given filter criteria.
        The criteria can include:
        -Sorting by a11y_overall (high to low) or alphabetically by name
        -Filtering by state (e.g., only show colleges in CA)
        -Filtering for colleges that have a disability cultural center
        -Filtering for colleges with minimum safety and inclusivity scores
        """
        raw_data = CollegeModel().filter_colleges(criteria)
        filtered_colleges = []
        for college in raw_data:
            # format the college as frontend expects
            college = CollegeService._format_college(college)
            filtered_colleges.append(college)

        return filtered_colleges

    @staticmethod
    def get_college_meta_by_slug(slug: str):
        """Lightweight lookup for page metadata (single small query)."""
        return CollegeModel().get_college_meta_by_slug(slug)

    @staticmethod
    def get_college_by_slug(slug: str):
        college = CollegeModel().get_college_by_slug(slug)
        if not college:
            return None
        formatted = CollegeService._format_college(college)

        needs_cat_avgs = bool(
            formatted.get("scores_unlocked")
            and not formatted.get("category_rating_averages")
        )
        parent_slug = college.get("parent_slug")
        state = college.get("state") or ""

        def fetch_cat_avgs():
            from app.models.review_model import ReviewModel
            from app.services.review_service import ReviewService

            try:
                rows = ReviewModel().get_ratings_rows(slug)
                cat_avgs = ReviewService._calculate_category_rating_averages(rows)
                min_cat = get_min_reviews_for_category()
                gated_cats = {
                    k: v for k, v in cat_avgs.items() if v.get("count", 0) >= min_cat
                }
                return gated_cats or None
            except ValueError:
                return None

        def fetch_parent():
            try:
                parents = CollegeModel().get_colleges_by_slugs([parent_slug])
                if parents:
                    p = parents[0]
                    return {
                        "slug": p["slug"],
                        "name": p.get("name"),
                        "city": p.get("city"),
                        "state": p.get("state"),
                    }
            except Exception:
                logger.exception("Could not load parent college for %s", slug)
            return None

        def fetch_children():
            try:
                return CollegeModel().get_child_colleges(slug) or None
            except Exception:
                logger.exception("Could not load child colleges for %s", slug)
                return None

        # Run all independent source, hierarchy, and state lookups concurrently
        # instead of 10-12 sequential Supabase HTTP round trips.
        with ThreadPoolExecutor(max_workers=8) as pool:
            f_community = pool.submit(CollegeService._get_community_sources, slug)
            f_base = pool.submit(CollegeService._get_sources, slug)
            f_id_programs = pool.submit(CollegeService._get_id_programs, slug)
            f_air = pool.submit(CollegeService._get_air_quality_source, slug)
            f_signals = pool.submit(CollegeService._get_campus_signal_sources, slug)
            f_sidewalk = pool.submit(CollegeService._get_sidewalk_maps_source, slug)
            f_ipeds_ic = pool.submit(CollegeService._get_ipeds_ic_source, slug)
            f_trans = pool.submit(CollegeService._get_trans_safety, state)
            f_children = pool.submit(fetch_children)
            f_parent = pool.submit(fetch_parent) if parent_slug else None
            f_cats = pool.submit(fetch_cat_avgs) if needs_cat_avgs else None

            community_sources = f_community.result()
            base_sources = f_base.result()
            id_programs = f_id_programs.result()
            air_quality = f_air.result()
            campus_signals = f_signals.result()
            sidewalk_maps = f_sidewalk.result()
            ipeds_ic = f_ipeds_ic.result()
            trans_safety = f_trans.result()
            children = f_children.result()
            parent = f_parent.result() if f_parent else None
            gated_cats = f_cats.result() if f_cats else None

        if gated_cats:
            formatted["category_rating_averages"] = gated_cats

        # Migration 014 replaces CeDaR's 2019 DCC flag (and SDS replaces DS when present)
        if "cedar" in base_sources:
            superseded = {"has_disability_cultural_center"}
            if "sds" in community_sources:
                superseded.add("has_disability_studies_program")
            base_sources["cedar"]["fields"] = [
                f for f in base_sources["cedar"]["fields"] if f not in superseded
            ]
        formatted["sources"] = {
            **base_sources,
            **id_programs,
            **air_quality,
            **community_sources,
            **campus_signals,
            **sidewalk_maps,
            **ipeds_ic,
            **trans_safety,
        }
        if parent:
            formatted["parent_college"] = parent
        if children:
            formatted["child_colleges"] = children
        return formatted

    @staticmethod
    def _get_sources(slug: str) -> Dict[str, Any]:
        """When each source's data was last checked, and what came from CeDaR."""
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_rows = pool.submit(CollegeModel().get_college_sources, slug)
                f_update = pool.submit(CollegeAccessModel().get_updates, slug, limit=1)
                rows = f_rows.result()
                update = f_update.result()
        except Exception:
            # The page is still useful without this
            logger.exception("Could not read the data sources for %s", slug)
            return {}
        sources: Dict[str, Any] = {
            name: {"checked_at": rows[name]["collected_at"]}
            for name in ("scorecard", "census")
            if rows.get(name)
        }
        cedar = rows.get("cedar")
        if cedar:
            # Newer details replace CeDaR's (see merge_college_sources)
            manual = (rows.get("manual") or {}).get("data") or {}
            newer = {*manual, *(update[0]["data"] if update else {})}
            sources["cedar"] = {
                "checked_at": cedar["collected_at"],
                "fields": sorted(set(cedar["data"]) - newer),
                "url": cedar["source_url"],
            }
        # An update with nothing in it is an undone one
        if update and update[0]["data"]:
            sources["college"] = {"checked_at": update[0]["provided_at"]}
        return sources

    @staticmethod
    def _get_id_programs(slug: str) -> Dict[str, Any]:
        """Official lists of intellectual disability programs that name this college."""
        try:
            rows = CollegeModel().get_id_program_sources(slug)
        except Exception:
            # Separate from _get_sources, so the other dates still show without it
            logger.exception("Could not read the ID programs for %s", slug)
            return {}
        programs: Dict[str, Any] = {}
        ctp, ihea = rows.get("ctp"), rows.get("ihea")
        if ctp:
            programs["ctp"] = {
                "checked_at": ctp["collected_at"],
                "url": ctp["source_url"],
            }
        if ihea:
            programs["ihea"] = {
                "checked_at": ihea["collected_at"],
                "url": ihea["source_url"],
                "program": ihea["data"]["program"],
                "status": ihea["data"]["status"],
            }
        listed = rows.get("thinkcollege")
        if listed:
            programs["thinkcollege"] = {
                "checked_at": listed["collected_at"],
                "url": listed["source_url"],
                "programs": listed["data"]["programs"],
            }
        return programs

    @staticmethod
    def _get_air_quality_source(slug: str) -> Dict[str, Any]:
        """EPA AirData source date and link for a college."""
        try:
            rows = CollegeModel().get_air_quality_source(slug)
        except Exception:
            # Separate from _get_sources, so the other dates still show without it
            logger.exception("Could not read air quality source for %s", slug)
            return {}
        aqi = rows.get("air_quality")
        if not aqi:
            return {}
        entry: Dict[str, Any] = {"checked_at": aqi["collected_at"]}
        if aqi.get("source_url"):
            entry["url"] = aqi["source_url"]
        return {"air_quality": entry}

    @staticmethod
    def _get_community_sources(slug: str) -> Dict[str, Any]:
        """DCC, DREAM, SDS, and NFB legal case sources for a college."""
        try:
            rows = CollegeModel().get_community_sources(slug)
        except Exception:
            # Separate from _get_sources, so other dates still show without migration 014
            logger.exception("Could not read community sources for %s", slug)
            return {}
        result: Dict[str, Any] = {}
        dcc = rows.get("dcc")
        if dcc:
            result["dcc"] = {
                "checked_at": dcc["collected_at"],
                "url": dcc["source_url"],
                **dcc["data"],
            }
        dream = rows.get("dream")
        if dream:
            result["dream"] = {
                "checked_at": dream["collected_at"],
                "url": dream["source_url"],
                "groups": dream["data"]["groups"],
            }
        sds = rows.get("sds")
        if sds:
            result["sds"] = {
                "checked_at": sds["collected_at"],
                "url": sds["source_url"],
                "programs": sds["data"]["programs"],
            }
        nfb = rows.get("nfb_cases")
        if nfb:
            result["nfb_cases"] = {
                "checked_at": nfb["collected_at"],
                "url": nfb["source_url"],
                "cases": nfb["data"]["cases"],
            }
        return result

    @staticmethod
    def _get_campus_signal_sources(slug: str) -> Dict[str, Any]:
        """Terrain, walkability, and automated web accessibility sources."""
        try:
            rows = CollegeModel().get_campus_signal_sources(slug)
        except Exception:
            # Separate from _get_sources, so other dates still show without migration 015
            logger.exception("Could not read campus signal sources for %s", slug)
            return {}
        result: Dict[str, Any] = {}
        for name in ("terrain", "walkability"):
            row = rows.get(name)
            if row:
                entry: Dict[str, Any] = {"checked_at": row["collected_at"]}
                if row.get("source_url"):
                    entry["url"] = row["source_url"]
                result[name] = entry
        web = rows.get("web_accessibility")
        if web:
            result["web_accessibility"] = {
                "checked_at": web["collected_at"],
                "url": web.get("source_url"),
                **(web.get("data") or {}),
            }
        return result

    @staticmethod
    def _get_sidewalk_maps_source(slug: str) -> Dict[str, Any]:
        """AccessMap and Project Sidewalk coverage date for a college."""
        try:
            rows = CollegeModel().get_sidewalk_maps_source(slug)
        except Exception:
            logger.exception("Could not read sidewalk maps source for %s", slug)
            return {}
        sw = rows.get("sidewalk_maps")
        if not sw:
            return {}
        return {"sidewalk_maps": {"checked_at": sw["collected_at"]}}

    @staticmethod
    def _get_ipeds_ic_source(slug: str) -> Dict[str, Any]:
        """IPEDS Institutional Characteristics source metadata (migration 018)."""
        try:
            rows = CollegeModel().get_ipeds_ic_source(slug)
        except Exception:
            logger.exception("Could not read ipeds_ic source for %s", slug)
            return {}
        row = rows.get("ipeds_ic")
        if not row:
            return {}
        entry: Dict[str, Any] = {"checked_at": row["collected_at"]}
        if row.get("source_url"):
            entry["url"] = row["source_url"]
        return {"ipeds_ic": entry}

    @staticmethod
    def _get_trans_safety(state: str) -> Dict[str, Any]:
        """State-level trans policy/safety context (MAP & Erin in the Morning)."""
        if not state:
            return {}
        cache_key = (using_test_tables(), state.upper())
        now = time.monotonic()
        cached = _TRANS_SAFETY_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]
        try:
            row = CollegeModel().get_state_trans_safety(state)
        except Exception:
            logger.exception("Could not read state_trans_safety for %s", state)
            return {}
        result: Dict[str, Any] = (
            {
                "trans_safety": {
                    "checked_at": row["collected_at"],
                    **(row.get("data") or {}),
                }
            }
            if row
            else {}
        )
        _TRANS_SAFETY_CACHE[cache_key] = (now + _TRANS_SAFETY_TTL_SECONDS, result)
        return result

    @staticmethod
    def get_num_colleges(criteria: FilterCollegesRequest):
        return CollegeModel().get_num_colleges(criteria)

    @staticmethod
    def compare_colleges(slugs: list[str], max_slugs: int = 10):
        """Fetch and format up to max_slugs unique colleges for side-by-side comparison."""
        unique_slugs = list(dict.fromkeys(s for s in slugs if s))[:max_slugs]
        if not unique_slugs:
            return []
        colleges = CollegeModel().get_colleges_by_slugs(unique_slugs)
        by_slug = {c["slug"]: CollegeService._format_college(c) for c in colleges}
        return [by_slug[s] for s in unique_slugs if s in by_slug]

    @staticmethod
    def _format_college(college):
        """Format a single college's data to match frontend expectations
        {id: 1,
        slug: "test-university-city-state",
        name: "Test University",
        city: "City",
        state: "ST",
        ratings: {
            a11y_overall: 4.5,
            safety_overall: 4.2,
            inclusivity_overall: 4.8
        },
        num_reviews: 42}
        """
        min_scores = get_min_reviews_for_scores()
        min_cat = get_min_reviews_for_category()
        min_id_group = get_min_reviews_for_identity_group()
        num_reviews = int(college.get("num_reviews") or 0)
        scores_unlocked = num_reviews >= min_scores

        college["min_reviews_required"] = min_scores
        college["min_reviews_for_identity_group"] = min_id_group
        college["scores_unlocked"] = scores_unlocked

        # Parse optional JSON-encoded metadata columns if stored as strings
        for json_field in (
            "accessibility_info",
            "university_summary",
            "category_rating_averages",
            "identity_summary",
        ):
            raw_val = college.get(json_field)
            if isinstance(raw_val, str):
                try:
                    college[json_field] = json.loads(raw_val)
                except json.JSONDecodeError:
                    college[json_field] = None

        if scores_unlocked:
            college["ratings"] = {
                "a11y_overall": college.get("a11y_overall"),
                "safety_overall": college.get("safety_overall"),
                "inclusivity_overall": college.get("inclusivity_overall"),
            }
            cat_avgs = college.get("category_rating_averages")
            if isinstance(cat_avgs, dict):
                gated = {
                    k: v
                    for k, v in cat_avgs.items()
                    if isinstance(v, dict) and (v.get("count") or 0) >= min_cat
                }
                college["category_rating_averages"] = gated or None

            id_summary = college.get("identity_summary")
            if isinstance(id_summary, dict):
                gated_id: Dict[str, Any] = {}
                for k, v in id_summary.items():
                    if isinstance(v, int) and not isinstance(v, bool):
                        if v >= min_id_group:
                            gated_id[k] = v
                    elif isinstance(v, dict):
                        sub = {
                            sk: sv
                            for sk, sv in v.items()
                            if isinstance(sv, int)
                            and not isinstance(sv, bool)
                            and sv >= min_id_group
                        }
                        if sub:
                            gated_id[k] = sub
                college["identity_summary"] = gated_id or None
        else:
            college["a11y_overall"] = None
            college["safety_overall"] = None
            college["inclusivity_overall"] = None
            college["ratings"] = {
                "a11y_overall": None,
                "safety_overall": None,
                "inclusivity_overall": None,
            }
            college["category_rating_averages"] = None
            college["identity_summary"] = None

        return {k: v for k, v in college.items() if k in PUBLIC_COLLEGE_FIELDS}

    @staticmethod
    def search_colleges(query: str, limit: int = 10):
        """
        fuzzy search for colleges.
        Returns the top `limit` colleges that best match the query.
        """
        if not query or not query.strip():
            return []

        colleges = CollegeModel().search_colleges(query, limit)
        return [CollegeService._format_college(c) for c in colleges]
