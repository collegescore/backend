"""Check AccessMap and Project Sidewalk coverage for each college campus/city.

Queries:
  - AccessMap `regions.geojson` (Taskar Center for Accessible Technology, UW)
  - Project Sidewalk `/v3/api/cities?filetype=json` (Makeability Lab, UW)

Matches each college's `(lat, lon)` against each region's polygon or bounding box
(with city/state name fallback when coordinates aren't available) and saves direct
campus/city map links to `college_sidewalk_maps`.

Safe by default: previews without writing unless `--apply` is passed, and refuses
to write to the real tables unless `--real-tables` is passed too.

Examples:
    python -m scripts.sidewalk_maps --all
    USE_TEST_TABLES=false python -m scripts.sidewalk_maps --all --apply --real-tables
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import (  # noqa: E402
    merge_sources,
    remove_others,
    save_source,
)
from scripts.crosswalk.enrich_colleges import (  # noqa: E402
    find_scorecard_schools,
    load_colleges,
)
from scripts.crosswalk.sources import SCORECARD_BATCH_SIZE, _get_json  # noqa: E402

ACCESSMAP_REGION_URLS = (
    "https://raw.githubusercontent.com/AccessMap/AccessMap/main/data/regions.geojson",
    "https://raw.githubusercontent.com/AccessMap/AccessMap/master/data/regions.geojson",
    "https://www.accessmap.app/data/regions.geojson",
)
ACCESSMAP_APP_URL = "https://www.accessmap.app/"
PROJECT_SIDEWALK_CITIES_URLS = (
    "https://sidewalk-sea.cs.washington.edu/v3/api/cities",
    "https://projectsidewalk.org/v3/api/cities",
)
PROJECT_SIDEWALK_HOME_URL = "https://projectsidewalk.org/"

# Fallback known AccessMap US regions when remote regions.geojson is unavailable
_FALLBACK_ACCESSMAP_REGIONS: Dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {
                "key": "wa.seattle",
                "name": "Seattle, WA",
                "bounds": [-122.459696, 47.481002, -122.224433, 47.734136],
            },
            "geometry": None,
        },
        {
            "type": "Feature",
            "properties": {
                "key": "wa.bellingham",
                "name": "Bellingham, WA",
                "bounds": [-122.548, 48.703, -122.406, 48.813],
            },
            "geometry": None,
        },
        {
            "type": "Feature",
            "properties": {
                "key": "wa.mountvernon",
                "name": "Mount Vernon, WA",
                "bounds": [-122.385, 48.382, -122.275, 48.458],
            },
            "geometry": None,
        },
    ],
}


@dataclass(frozen=True)
class AccessMapRegion:
    key: str
    name: str
    bounds: Optional[Tuple[float, float, float, float]]  # (west, south, east, north)
    polygons: Tuple[Tuple[Tuple[float, float], ...], ...]


@dataclass(frozen=True)
class SidewalkCity:
    city_id: str
    name: str
    url: str
    bounds: Optional[Tuple[float, float, float, float]]  # (west, south, east, north)


def _point_in_ring(lon: float, lat: float, ring: Sequence[Tuple[float, float]]) -> bool:
    """Standard ray-casting point-in-polygon check for a closed linear ring."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat):
            x_intersect = (xj - xi) * (lat - yi) / (yj - yi) + xi
            if lon < x_intersect:
                inside = not inside
        j = i
    return inside


def _in_bounds(
    lon: float, lat: float, bounds: Tuple[float, float, float, float]
) -> bool:
    west, south, east, north = bounds
    return west <= lon <= east and south <= lat <= north


def parse_accessmap_regions(geojson: Dict[str, Any]) -> List[AccessMapRegion]:
    """Parse AccessMap `regions.geojson` into region polygons and bounds."""
    regions: List[AccessMapRegion] = []
    for feat in geojson.get("features") or []:
        props = feat.get("properties") or {}
        key = str(props.get("key") or "").strip()
        name = str(props.get("name") or key).strip()
        if not key:
            continue

        raw_bounds = props.get("bounds")
        bounds: Optional[Tuple[float, float, float, float]] = None
        if isinstance(raw_bounds, list) and len(raw_bounds) == 4:
            try:
                bounds = (
                    float(raw_bounds[0]),
                    float(raw_bounds[1]),
                    float(raw_bounds[2]),
                    float(raw_bounds[3]),
                )
            except (TypeError, ValueError):
                bounds = None

        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        rings: List[Tuple[Tuple[float, float], ...]] = []
        if gtype == "Polygon" and coords:
            rings.append(tuple((float(p[0]), float(p[1])) for p in coords[0]))
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly:
                    rings.append(tuple((float(p[0]), float(p[1])) for p in poly[0]))

        regions.append(
            AccessMapRegion(key=key, name=name, bounds=bounds, polygons=tuple(rings))
        )
    return regions


def parse_project_sidewalk_cities(data: Dict[str, Any]) -> List[SidewalkCity]:
    """Parse Project Sidewalk `/v3/api/cities` JSON into public US deployment cities."""
    cities: List[SidewalkCity] = []
    for item in data.get("cities") or []:
        if item.get("visibility") not in (None, "public"):
            continue
        city_id = str(item.get("city_id") or "").strip()
        name = str(
            item.get("city_name_formatted") or item.get("city_name_short") or city_id
        ).strip()
        url = str(item.get("url") or "").strip().rstrip("/")
        if not city_id or not url:
            continue
        raw_bounds = item.get("bounds")
        bounds: Optional[Tuple[float, float, float, float]] = None
        if isinstance(raw_bounds, dict):
            try:
                bounds = (
                    float(raw_bounds["west"]),
                    float(raw_bounds["south"]),
                    float(raw_bounds["east"]),
                    float(raw_bounds["north"]),
                )
            except (KeyError, TypeError, ValueError):
                bounds = None
        cities.append(SidewalkCity(city_id=city_id, name=name, url=url, bounds=bounds))
    return cities


def find_accessmap_match(
    lat: Optional[float],
    lon: Optional[float],
    city: str,
    state: str,
    regions: Sequence[AccessMapRegion],
) -> Optional[Dict[str, Any]]:
    """Return AccessMap metadata + campus-centered URL if covered."""
    if lat is not None and lon is not None:
        for reg in regions:
            hit = False
            if reg.polygons:
                hit = any(_point_in_ring(lon, lat, ring) for ring in reg.polygons)
            elif reg.bounds:
                hit = _in_bounds(lon, lat, reg.bounds)
            if hit:
                return {
                    "region_key": reg.key,
                    "region_name": reg.name,
                    "url": (
                        f"{ACCESSMAP_APP_URL}?region={reg.key}"
                        f"&lon={lon:.5f}&lat={lat:.5f}&z=16"
                    ),
                }

    # City/state fallback when coordinates are missing
    target = f"{city.strip().lower()}, {state.strip().lower()}"
    for reg in regions:
        if reg.name.strip().lower() == target or reg.key.lower() == (
            f"{state.strip().lower()}.{city.strip().lower().replace(' ', '')}"
        ):
            return {
                "region_key": reg.key,
                "region_name": reg.name,
                "url": f"{ACCESSMAP_APP_URL}?region={reg.key}",
            }
    return None


def find_project_sidewalk_match(
    lat: Optional[float],
    lon: Optional[float],
    city: str,
    state: str,
    cities: Sequence[SidewalkCity],
) -> Optional[Dict[str, Any]]:
    """Return Project Sidewalk deployment metadata + URL if covered."""
    if lat is not None and lon is not None:
        for item in cities:
            if item.bounds and _in_bounds(lon, lat, item.bounds):
                return {
                    "city_id": item.city_id,
                    "city_name": item.name,
                    "url": item.url,
                }

    target = f"{city.strip().lower()}, {state.strip().lower()}"
    for item in cities:
        if item.name.strip().lower() == target:
            return {
                "city_id": item.city_id,
                "city_name": item.name,
                "url": item.url,
            }
    return None


def match_colleges_sidewalk_maps(
    colleges: Iterable[Dict[str, Any]],
    accessmap_regions: Sequence[AccessMapRegion],
    sidewalk_cities: Sequence[SidewalkCity],
    coords_by_slug: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Tuple[List[Dict[str, Any]], Counter[str]]:
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()

    for college in colleges:
        slug = college["slug"]
        lat: Optional[float] = college.get("lat")
        lon: Optional[float] = college.get("lon")
        if (lat is None or lon is None) and coords_by_slug and slug in coords_by_slug:
            lat, lon = coords_by_slug[slug]

        city = str(college.get("city") or "")
        state = str(college.get("state") or "")
        am = find_accessmap_match(lat, lon, city, state, accessmap_regions)
        ps = find_project_sidewalk_match(lat, lon, city, state, sidewalk_cities)
        if not am and not ps:
            continue

        data: Dict[str, Any] = {}
        if am:
            data["accessmap"] = am
            counts["accessmap"] += 1
        if ps:
            data["project_sidewalk"] = ps
            counts["project_sidewalk"] += 1
        rows.append(
            {
                "college_slug": slug,
                "data": data,
                "source_url": ACCESSMAP_APP_URL if am else PROJECT_SIDEWALK_HOME_URL,
                "collected_at": collected_at,
            }
        )
    return rows, counts


def _fetch_first_json(
    urls: Sequence[str], params: Dict[str, str], label: str
) -> Optional[Dict[str, Any]]:
    for url in urls:
        try:
            data = _get_json(url, params, missing_ok=True)
            if isinstance(data, dict):
                return data
        except RuntimeError as exc:
            print(f"Note: {label} at {url} unavailable ({exc})", flush=True)
    return None


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Match colleges to AccessMap regions and Project Sidewalk cities."
    )
    parser.add_argument("--accessmap-file", type=Path, help="Local regions.geojson.")
    parser.add_argument(
        "--sidewalk-file", type=Path, help="Local Project Sidewalk cities.json."
    )
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--limit", type=int, default=100)
    amount.add_argument("--all", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--real-tables", action="store_true")
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    am_json: Dict[str, Any]
    if args.accessmap_file:
        am_json = json.loads(args.accessmap_file.read_text(encoding="utf-8"))
    else:
        fetched_am = _fetch_first_json(ACCESSMAP_REGION_URLS, {}, "AccessMap")
        if fetched_am is None:
            print(
                "Using built-in AccessMap US regions fallback "
                "(pass --accessmap-file to override).",
                flush=True,
            )
            am_json = _FALLBACK_ACCESSMAP_REGIONS
        else:
            am_json = fetched_am

    ps_json: Dict[str, Any]
    if args.sidewalk_file:
        ps_json = json.loads(args.sidewalk_file.read_text(encoding="utf-8"))
    else:
        ps_json = (
            _fetch_first_json(
                PROJECT_SIDEWALK_CITIES_URLS, {"filetype": "json"}, "Project Sidewalk"
            )
            or {}
        )
    regions = parse_accessmap_regions(am_json)
    cities = parse_project_sidewalk_cities(ps_json)
    print(
        f"Loaded {len(regions)} AccessMap regions and "
        f"{len(cities)} Project Sidewalk cities."
    )

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    if not args.all:
        colleges = colleges[: args.limit]

    # Resolve coordinates from Scorecard for any college missing lat/lon
    coords_by_slug: Dict[str, Tuple[float, float]] = {}
    need_coords = [c for c in colleges if c.get("lat") is None or c.get("lon") is None]
    for start in range(0, len(need_coords), SCORECARD_BATCH_SIZE):
        batch = need_coords[start : start + SCORECARD_BATCH_SIZE]
        schools = find_scorecard_schools(batch)
        for slug, sc in schools.items():
            if sc.get("lat") is not None and sc.get("lon") is not None:
                coords_by_slug[slug] = (float(sc["lat"]), float(sc["lon"]))

    rows, counts = match_colleges_sidewalk_maps(
        colleges, regions, cities, coords_by_slug=coords_by_slug
    )
    print(
        f"Matched {len(rows)}/{len(colleges)} colleges "
        f"(accessmap={counts['accessmap']}, project_sidewalk={counts['project_sidewalk']})."
    )
    if args.apply:
        if rows:
            save_source(supabase, "sidewalk_maps", rows)
        removed = remove_others(
            supabase, "sidewalk_maps", {r["college_slug"] for r in rows}
        )
        changed = merge_sources(supabase)
        print(
            f"Saved {len(rows)} rows, removed {len(removed)} stale rows; "
            f"merged {changed} colleges."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
