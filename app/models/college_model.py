import re

from app.db import get_supabase, get_table_name, using_test_tables
from typing import Any, Dict

from app.lib.utils import get_pagination_range
from app.schemas.college_schema import FilterCollegesRequest

# Too common to help, and "in" or "at" would match the middle of other words
SMALL_WORDS = {"a", "an", "and", "at", "for", "in", "of", "the"}


# Without "https://", only these make a search a web address
WEBSITE_ENDINGS = {"com", "edu", "gov", "info", "net", "org", "us"}

STATES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "american samoa": "AS",
    "guam": "GU",
    "northern mariana islands": "MP",
    "puerto rico": "PR",
    "virgin islands": "VI",
}

SIZE = "university_summary->total_enrollment"


def search_words(text: str) -> list[str]:
    """The letters and numbers in a search. Leaving everything else out also
    keeps anyone from adding their own conditions to the database filter."""
    return re.findall(r"[^\W_]+", text[:200].lower())


def search_website(text: str) -> str:
    """The site in a web address such as "https://www.miamioh.edu/apply", here
    "miamioh.edu". Empty if the search isn't a web address."""
    found = re.match(
        r"(https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)(?:[/?#:]\S*)?$",
        text.strip().lower(),
    )
    if not found:
        return ""
    scheme, site = found.groups()
    return site if scheme or site.rsplit(".", 1)[1] in WEBSITE_ENDINGS else ""


def split_state(words: list[str]) -> tuple[list[str], list[str]]:
    """Splits "miami", "ohio" into the name and the state. Only a state at the end
    counts, and not in names such as "university of virginia"."""
    for size in (3, 2, 1):
        name, state = words[:-size], words[-size:]
        if " ".join(state) in STATES:
            if set(name) - SMALL_WORDS and name[-1] != "of":
                return name, state
            break  # Don't go on to find "virginia" in "west virginia"
    return words, []


def match_search(query: Any, text: str) -> Any:
    """Keeps the colleges that match a search, which is a web address, or words.
    Every word has to be in the name, city or state, in any order, so that
    "washington seattle" finds University of Washington-Seattle Campus. Only
    letters, numbers, dots and hyphens from the search reach the filter."""
    site = search_website(text)
    if site:
        # A college's pages can be on another part of its site
        parts = site.split(".")
        if parts[-1] in ("com", "edu", "net", "org"):
            site = ".".join(parts[-2:])
        return query.or_(
            ",".join(f'inst_url.ilike."{start}{site}%"' for start in ("", "%/", "%."))
        )

    words, state = split_state(search_words(text))
    if not words:
        # A search with no letters or numbers, such as "%", matches nothing
        return query.eq("slug", "")
    for word in ([w for w in words if w not in SMALL_WORDS] or words)[:8]:
        if len(word) == 2:
            # Short ones, such as "oh" or "uw", are in the middle of many words
            query = query.or_(
                f'name.ilike."{word}%",name.ilike."% {word}%",'
                f'name.ilike."%-{word}%",city.ilike."{word}%",'
                f"state.eq.{word.upper()}"
            )
            continue
        # "johns" also finds "John's"
        if len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        query = query.or_(
            f"name.ilike.%{word}%,city.ilike.%{word}%,state.ilike.%{word}%"
        )
    if state:
        # "_" matches a space or a hyphen
        place = "_".join(state)
        query = query.or_(
            f"name.ilike.%{place}%,city.ilike.%{place}%,"
            f"state.eq.{STATES[' '.join(state)]}"
        )
    return query


def search_rank(college: Dict[str, Any], text: str) -> tuple:
    """Sorts an exact name or website first, then places with the whole search in
    order, then a name and state, then places with its words. Within each, the
    biggest colleges come first, because that is usually the one meant: "madison"
    is the University of Wisconsin-Madison"""
    bigger_first = (-(college.get("size") or 0), college.get("name") or "")
    site = search_website(text)
    if site:
        is_same = search_website(college.get("inst_url") or "") == site
        return (0 if is_same else 1, *bigger_first)

    words = search_words(text)
    phrase = " ".join(words)
    name_phrase = " ".join(split_state(words)[0])
    name, city, state = (
        " ".join(search_words(college.get(field) or ""))
        for field in ("name", "city", "state")
    )
    if name == phrase:
        place = 0
    elif any(f" {phrase}" in f" {field}" for field in (name, city, state)):
        place = 1
    elif f" {name_phrase}" in f" {name}":
        place = 2
    else:
        place = 3
    return (place, *bigger_first)


INFO_FLAGS = (
    "has_disability_cultural_center",
    "has_deaf_culture_center",
    "has_asl_program",
    "has_disability_studies_program",
    "has_deaf_studies_program",
    "has_braille_courses",
    "has_autism_program",
    "has_deaf_hoh_program",
    "has_intellectual_disability_program",
    "has_ld_adhd_program",
    "has_disability_coaching",
    "has_disability_tutoring",
    "has_disability_testing",
)

# Allowlisted substrings matched against CeDaR JSONB fields
ACCOMMODATION_FILTERS = {
    "interpreters": "Sign language interpreters",
    "cart": "CART or C-Print",
    "assistive_tech": "Assistive technology",
    "housing": "Accommodations in residence halls",
    "dietary": "Dietary accommodations",
    "service_animals": "Service animals",
    "priority_registration": "Priority registration",
    "reduced_courseload": "Reduced courseload",
    "course_substitutions": "Course substitutions",
    "medical_leave": "Medical leave",
    "internships": "internships, externships",
    "study_abroad": "study abroad",
}

CEDAR_SERVICE_FILTERS = {
    "mentoring": "Mentoring for students with disabilities",
    "transition_program": "Dedicated transition program",
    "social_supports": "navigate social interactions",
    "pca_referrals": "personal care attendants",
    "equipment_repair": "Repair services",
}

COUNSELING_FILTERS = {
    "long_term": "Long-term counseling",
    "crisis_line": "24/7 Mental health hotline",
    "support_groups": "Support groups",
    "peer_counselors": "Peer counselors",
    "online_mental_health": "Online mental health",
}

IPEDS_SERVICE_FILTERS = {
    "on_campus_housing": "offers_on_campus_housing",
    "distance_courses": "offers_distance_courses",
    "distance_programs": "offers_distance_programs",
    "academic_counseling": "offers_academic_counseling",
    "placement_services": "offers_placement_services",
}


def has_flag(flag: str) -> str:
    """The filter for colleges that we know have a program or service"""
    known = f"accessibility_info->>{flag}.eq.true"
    return f"dcc.eq.true,{known}" if flag == "has_disability_cultural_center" else known


class CollegeModel:
    """Database operations for colleges"""

    CAMPUS_SIZE_RANGES = {
        "very_small": (None, 1500),
        "small": (1500, 5000),
        "medium": (5000, 15000),
        "large": (15000, 25000),
        "very_large": (25000, None),
    }

    @staticmethod
    def _apply_base_filters(q, criteria: FilterCollegesRequest):
        """Apply base filters to the query based on the given criteria."""
        if criteria.q and criteria.q.strip():
            q = match_search(q, criteria.q)
        if criteria.state:
            q = q.eq("state", criteria.state)
        if criteria.has_detailed_info is True:
            q = q.not_.is_("accessibility_info", "null")
        if criteria.school_type:
            q = q.eq("university_summary->>school_type", criteria.school_type)
        if criteria.school_ownership:
            q = q.eq("university_summary->>school_ownership", criteria.school_ownership)
        if (
            criteria.campus_size
            and criteria.campus_size in CollegeModel.CAMPUS_SIZE_RANGES
        ):
            low, high = CollegeModel.CAMPUS_SIZE_RANGES[criteria.campus_size]
            if low is not None:
                q = q.gte("university_summary->total_enrollment", low)
            if high is not None:
                q = q.lt("university_summary->total_enrollment", high)
        for flag in INFO_FLAGS:
            if getattr(criteria, flag, None) is not True:
                continue
            if flag == "has_disability_cultural_center":
                q = q.or_(has_flag(flag))
            else:
                q = q.eq(f"accessibility_info->>{flag}", "true")
        if criteria.accommodations:
            for key in criteria.accommodations.split(","):
                pattern = ACCOMMODATION_FILTERS.get(key.strip())
                if pattern:
                    q = q.ilike(
                        "accessibility_info->>accommodations_provided",
                        f"%{pattern}%",
                    )
        if criteria.services:
            for key in criteria.services.split(","):
                pattern = CEDAR_SERVICE_FILTERS.get(key.strip())
                if pattern:
                    q = q.ilike(
                        "accessibility_info->>disability_services",
                        f"%{pattern}%",
                    )
        if criteria.counseling:
            for key in criteria.counseling.split(","):
                pattern = COUNSELING_FILTERS.get(key.strip())
                if pattern:
                    q = q.ilike(
                        "accessibility_info->>counseling_services",
                        f"%{pattern}%",
                    )
        if criteria.campus_services:
            for key in criteria.campus_services.split(","):
                field = IPEDS_SERVICE_FILTERS.get(key.strip())
                if field:
                    q = q.eq(f"accessibility_info->ipeds_ic->>{field}", "true")
        if criteria.terrain == "flat":
            q = q.eq(
                "accessibility_info->city_overview->terrain->>hilliness_label",
                "Mostly flat",
            )
        elif criteria.terrain == "flat_or_gentle":
            q = q.in_(
                "accessibility_info->city_overview->terrain->>hilliness_label",
                ["Mostly flat", "Gentle slopes"],
            )
        if criteria.min_transit > 0:
            q = q.gte(
                "accessibility_info->city_overview->transit_accessibility->overall_score",
                criteria.min_transit,
            )
        if criteria.min_walkability > 0:
            q = q.gte(
                "accessibility_info->city_overview->walkability->walk_score",
                criteria.min_walkability,
            )
        if criteria.good_air_quality is True:
            q = q.lte(
                "accessibility_info->city_overview->air_quality->median_aqi",
                50,
            )
        if criteria.has_sidewalk_map is True:
            q = q.not_.is_("accessibility_info->city_overview->sidewalk_maps", "null")
        if criteria.min_a11y > 0:
            q = q.gte("a11y_overall", criteria.min_a11y)
        if criteria.min_safety > 0:
            q = q.gte("safety_overall", criteria.min_safety)
        if criteria.min_inclusivity > 0:
            q = q.gte("inclusivity_overall", criteria.min_inclusivity)
        return q

    def get_college_by_slug(self, slug: str):
        """Get a college by its slug"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("*")
            .eq("slug", slug)
            .execute()
        )
        if not response.data:
            raise ValueError("College not found")
        return response.data[0]

    def get_college_meta_by_slug(self, slug: str):
        """Lightweight metadata lookup for page <title>/description."""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("slug, name, city, state")
            .eq("slug", slug)
            .execute()
        )
        if not response.data:
            raise ValueError("College not found")
        return response.data[0]

    def get_college_sources(self, slug: str) -> Dict:
        """Each source's row for a college, or None where a source has nothing"""
        dated = {"scorecard": "", "census": "", "cedar": ",data,source_url"}
        columns = [
            f"{name}:{get_table_name(f'college_{name}')}(collected_at{extra})"
            for name, extra in dated.items()
        ]
        columns.append(f"manual:{get_table_name('college_manual')}(data)")
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(",".join(columns))
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_id_program_sources(self, slug: str) -> Dict:
        """What the sources for intellectual disability programs say about a college"""
        columns = ",".join(
            f"{name}:{get_table_name(f'college_{name}')}(collected_at,data,source_url)"
            for name in ("ctp", "ihea", "thinkcollege")
        )
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(columns)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_air_quality_source(self, slug: str) -> Dict:
        """Air quality source metadata for a college, if migration 013 has been run."""
        column = f"air_quality:{get_table_name('college_air_quality')}(collected_at,source_url)"
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(column)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_community_sources(self, slug: str) -> Dict:
        """DCC, DREAM, SDS, and NFB legal sources for a college (migration 014)."""
        columns = ",".join(
            f"{name}:{get_table_name(f'college_{name}')}(collected_at,data,source_url)"
            for name in ("dcc", "dream", "sds", "nfb_cases")
        )
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(columns)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_campus_signal_sources(self, slug: str) -> Dict:
        """Terrain, walkability, and web accessibility sources (migration 015)."""
        columns = ",".join(
            f"{name}:{get_table_name(f'college_{name}')}(collected_at,data,source_url)"
            for name in ("terrain", "walkability", "web_accessibility")
        )
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(columns)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_sidewalk_maps_source(self, slug: str) -> Dict:
        """AccessMap and Project Sidewalk coverage source (migration 016)."""
        column = f"sidewalk_maps:{get_table_name('college_sidewalk_maps')}(collected_at,source_url)"
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(column)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_ipeds_ic_source(self, slug: str) -> Dict:
        """IPEDS Institutional Characteristics source date (migration 018)."""
        column = (
            f"ipeds_ic:{get_table_name('college_ipeds_ic')}(collected_at,source_url)"
        )
        response = (
            get_supabase()
            .table(get_table_name("colleges"))
            .select(column)
            .eq("slug", slug)
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_state_trans_safety(self, state: str) -> Dict:
        """State-level trans safety & policy data (migration 017)."""
        response = (
            get_supabase()
            .table(get_table_name("state_trans_safety"))
            .select("state,data,collected_at")
            .eq("state", state.upper())
            .execute()
        )
        return response.data[0] if response.data else {}

    def get_all_state_trans_safety(self) -> list[Dict[str, Any]]:
        """All state-level trans safety & policy rows (migration 017)."""
        response = (
            get_supabase()
            .table(get_table_name("state_trans_safety"))
            .select("state,data")
            .execute()
        )
        return response.data or []

    def update_college(self, slug: str, data: Dict):
        """Update a college's information"""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .update(data)
            .eq("slug", slug)
            .execute()
        )
        if not response.data:
            raise ValueError("Failed to update college")
        return response.data[0]

    def filter_colleges(self, criteria: FilterCollegesRequest):
        """
        Filter colleges based on the given criteria.
        criteria can include:
        -Sorting by a11y_overall (high to low) or alphabetically by name
        -Filtering by state (e.g., only show colleges in CA)
        -Filtering for colleges that have a disability cultural center
        -Filtering for colleges with minimum safety and inclusivity scores
        -Page number for pagination
        -Limit for how many colleges to return for a page
        """

        supabase = get_supabase()
        table = supabase.table(get_table_name("colleges"))

        # range for pagination
        start_index, stop_index = get_pagination_range(
            criteria.page,
            criteria.limit,
        )

        flags = [f for f in INFO_FLAGS if f in criteria.looking_for.split(",")]
        if criteria.sort_by == "looking_for" and flags:
            return self._filter_by_matches(criteria, flags, start_index, stop_index)

        if criteria.sort_by == "trans_safety_high_low" and not criteria.state:
            return self._filter_by_trans_safety(criteria, start_index, stop_index)

        query = CollegeModel._apply_base_filters(table.select("*"), criteria)
        response = (
            CollegeModel._in_order(query, criteria)
            .range(start_index, stop_index)
            .execute()
        )
        return response.data

    @staticmethod
    def _in_order(query, criteria: FilterCollegesRequest):
        # Ranking / sort order
        sort_orders = {
            "a11y_high_low": ("a11y_overall", True),
            "safety_high_low": ("safety_overall", True),
            "inclusivity_high_low": ("inclusivity_overall", True),
            "most_reviewed": ("num_reviews", True),
            "disabled_pct_high_low": (
                "accessibility_info->ipeds_ic->disabled_undergrad_pct",
                True,
            ),
            "dhh_community_high_low": (
                "accessibility_info->city_overview->dhh_community->young_adult_dhh_count",
                True,
            ),
            "transit_high_low": (
                "accessibility_info->city_overview->transit_accessibility->overall_score",
                True,
            ),
            "walkability_high_low": (
                "accessibility_info->city_overview->walkability->walk_score",
                True,
            ),
            "flattest_campus": (
                "accessibility_info->city_overview->terrain->avg_grade_percent",
                False,
            ),
            "air_quality_best": (
                "accessibility_info->city_overview->air_quality->median_aqi",
                False,
            ),
            "grad_rate_high_low": (
                "university_summary->student_demographics->completion_rate",
                True,
            ),
            "first_gen_high_low": (
                "university_summary->student_demographics->first_generation_percentage",
                True,
            ),
            "enrollment_high_low": (SIZE, True),
            "enrollment_low_high": (SIZE, False),
        }

        if criteria.sort_by == "alphabetical":
            query = query.order("name", desc=False)
        elif criteria.sort_by == "alphabetical_desc":
            query = query.order("name", desc=True)
        elif criteria.sort_by in sort_orders:
            column, desc = sort_orders[criteria.sort_by]
            query = query.order(column, desc=desc, nullsfirst=False)
            # Few colleges have a score, so put the likeliest match first when searching
            if criteria.sort_by == "a11y_high_low" and criteria.q:
                query = query.order(SIZE, desc=True, nullsfirst=False)
        else:
            query = query.order("a11y_overall", desc=True, nullsfirst=False)
            if criteria.q:
                query = query.order(SIZE, desc=True, nullsfirst=False)

        # Most colleges have no score, and some share a name. Without a fixed order
        # for ties, a college could be on two pages, or on none
        if criteria.sort_by not in ("alphabetical", "alphabetical_desc"):
            query = query.order("name", desc=False)
        return query.order("slug", desc=False)

    def _filter_by_matches(
        self,
        criteria: FilterCollegesRequest,
        flags: list[str],
        start_index: int,
        stop_index: int,
    ) -> list[Dict[str, Any]]:
        """A page of colleges, with those known to have the most of these first. The
        others come after them, because we may only be missing their information."""
        table = get_table_name("colleges")
        columns = ",".join(f"{flag}:accessibility_info->>{flag}" for flag in flags)
        found: list[Any] = []
        while len(found) % 1000 == 0:  # The most that Supabase returns at once
            query = get_supabase().table(table).select(f"slug,dcc,{columns}")
            query = CollegeModel._apply_base_filters(query, criteria)
            query = query.or_(",".join(has_flag(flag) for flag in flags))
            query = CollegeModel._in_order(query, criteria)
            rows = query.range(len(found), len(found) + 999).execute().data
            if not rows:
                break
            found.extend(rows)

        def matches(college: Dict[str, Any]) -> int:
            return sum(
                college[flag] == "true"
                or (flag == "has_disability_cultural_center" and college["dcc"] is True)
                for flag in flags
            )

        found.sort(key=matches, reverse=True)  # Ties keep their order
        slugs = [college["slug"] for college in found[start_index : stop_index + 1]]
        by_slug = {c["slug"]: c for c in self.get_colleges_by_slugs(slugs)}
        page = [by_slug[slug] for slug in slugs if slug in by_slug]
        if stop_index < len(found):
            return page

        others = get_supabase().table(table).select("*")
        others = CollegeModel._apply_base_filters(others, criteria)
        for flag in flags:
            info = f"accessibility_info->>{flag}"
            others = others.or_(f"{info}.is.null,{info}.neq.true")
        if "has_disability_cultural_center" in flags:
            others = others.or_("dcc.is.null,dcc.eq.false")
        others = CollegeModel._in_order(others, criteria).range(
            max(0, start_index - len(found)), stop_index - len(found)
        )
        return page + others.execute().data

    def _filter_by_trans_safety(
        self,
        criteria: FilterCollegesRequest,
        start_index: int,
        stop_index: int,
    ) -> list[Dict[str, Any]]:
        """Rank matching colleges by their state's MAP trans policy equality score
        (highest first, unknown states last), preserving deterministic tie-breaking."""
        scores: Dict[str, float] = {}
        try:
            for row in self.get_all_state_trans_safety():
                state_code = (row.get("state") or "").upper()
                data = row.get("data") or {}
                raw_score = data.get("map_score")
                if state_code and isinstance(raw_score, (int, float)):
                    scores[state_code] = float(raw_score)
        except Exception:
            scores = {}

        table = get_table_name("colleges")
        if not scores:
            query = CollegeModel._apply_base_filters(
                get_supabase().table(table).select("*"), criteria
            )
            return (
                CollegeModel._in_order(query, criteria)
                .range(start_index, stop_index)
                .execute()
                .data
            )

        found: list[Any] = []
        while len(found) % 1000 == 0:
            query = get_supabase().table(table).select("slug,state")
            query = CollegeModel._apply_base_filters(query, criteria)
            query = CollegeModel._in_order(query, criteria)
            rows = query.range(len(found), len(found) + 999).execute().data
            if not rows:
                break
            found.extend(rows)

        def score_key(college: Dict[str, Any]) -> tuple[bool, float]:
            score = scores.get((college.get("state") or "").upper())
            return (True, 0.0) if score is None else (False, -score)

        found.sort(key=score_key)
        slugs = [college["slug"] for college in found[start_index : stop_index + 1]]
        by_slug = {c["slug"]: c for c in self.get_colleges_by_slugs(slugs)}
        return [by_slug[slug] for slug in slugs if slug in by_slug]

    def search_colleges(self, query: str, limit: int = 10):
        supabase = get_supabase()
        if not search_words(query):
            return []
        search = supabase.table(get_table_name("colleges")).select(
            f"slug, name, city, state, inst_url, size:{SIZE}"
        )
        search = match_search(search, query)
        search = search.order(SIZE, desc=True, nullsfirst=False).limit(1000)
        found: list[Any] = search.execute().data or []
        found.sort(key=lambda college: search_rank(college, query))
        slugs = [college["slug"] for college in found[:limit]]
        by_slug = {c["slug"]: c for c in self.get_colleges_by_slugs(slugs)}
        return [by_slug[slug] for slug in slugs if slug in by_slug]

    def get_colleges_by_slugs(self, slugs: list[str]):
        """Get multiple colleges matching the provided list of slugs."""
        if not slugs:
            return []
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("*")
            .in_("slug", slugs)
            .execute()
        )
        return response.data or []

    def get_child_colleges(self, parent_slug: str):
        """Return branch campuses and department listings nested under this parent university."""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("slug, name, city, state, university_type")
            .eq("parent_slug", parent_slug)
            .order("name", desc=False)
            .execute()
        )
        return response.data or []

    def get_num_colleges(self, criteria: FilterCollegesRequest):
        """Get the number of colleges that match the given filter criteria."""
        supabase = get_supabase()
        query = supabase.table(get_table_name("colleges")).select(
            "id", count="exact", head=True
        )
        query = CollegeModel._apply_base_filters(query, criteria)
        response = query.execute()
        return response.count or 0

    def get_colleges_pending_refresh(self, cutoff_iso: str):
        """Colleges with pending review updates whose last refresh is null or older than cutoff."""
        supabase = get_supabase()
        response = (
            supabase.table(get_table_name("colleges"))
            .select("slug, pending_review_updates, last_aggregated_at")
            .gt("pending_review_updates", 0)
            .or_(f"last_aggregated_at.is.null,last_aggregated_at.lte.{cutoff_iso}")
            .execute()
        )
        return response.data or []

    def increment_pending_updates(self, slug: str) -> Dict[str, Any]:
        """Atomically increment pending_review_updates on a college row and return the new count + last_aggregated_at."""
        response = (
            get_supabase()
            .rpc(
                "increment_college_pending_updates",
                {"use_test_tables": using_test_tables(), "target_slug": slug},
            )
            .execute()
        )
        if not response.data:
            raise ValueError("College not found")
        row = response.data[0] if isinstance(response.data, list) else response.data
        return row

    def apply_score_refresh(
        self, slug: str, data: Dict[str, Any], consumed_pending: int
    ) -> Dict[str, Any]:
        """Atomically write refreshed college aggregates and subtract consumed_pending from pending_review_updates."""
        response = (
            get_supabase()
            .rpc(
                "apply_college_score_refresh",
                {
                    "use_test_tables": using_test_tables(),
                    "target_slug": slug,
                    "p_safety_overall": data.get("safety_overall"),
                    "p_inclusivity_overall": data.get("inclusivity_overall"),
                    "p_a11y_overall": data.get("a11y_overall"),
                    "p_num_reviews": data.get("num_reviews", 0),
                    "p_category_rating_averages": data.get("category_rating_averages"),
                    "p_identity_summary": data.get("identity_summary"),
                    "p_snapshot_at": data.get("last_aggregated_at"),
                    "p_consumed_pending": max(int(consumed_pending or 0), 0),
                },
            )
            .execute()
        )
        if not response.data:
            raise ValueError("Failed to update college")
        row = response.data[0] if isinstance(response.data, list) else response.data
        return row
