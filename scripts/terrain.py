"""Compute campus terrain hilliness using the Open-Meteo Elevation API (Copernicus DEM).

Samples a 3x3 grid within `radius_m` (default 500 m) of each college's coordinates
(resolved from College Scorecard when not already on the row), batches up to 11
colleges (99 points) per HTTP request, computes elevation relief and adjacent slope
grades, and saves results to `college_terrain`.

Safe by default: previews without writing unless `--apply` is passed, and refuses
to write to the real tables unless `--real-tables` is passed too.

Examples:
    python -m scripts.terrain --limit 10
    USE_TEST_TABLES=false python -m scripts.terrain --all --apply --real-tables
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import merge_sources, save_source  # noqa: E402
from scripts.crosswalk.enrich_colleges import (  # noqa: E402
    find_scorecard_schools,
    load_colleges,
)
from scripts.crosswalk.sources import SCORECARD_BATCH_SIZE, _get_json  # noqa: E402

OPEN_METEO_ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
ELEVATION_SOURCE_URL = "https://open-meteo.com/en/docs/elevation-api"
DEFAULT_RADIUS_M = 500
METERS_PER_DEG_LAT = 111_320.0
# Open-Meteo accepts up to 100 coordinates per request; 11 colleges * 9 points = 99
COLLEGES_PER_ELEVATION_BATCH = 11
REQUEST_PAUSE_SECONDS = 1.2
RATE_LIMIT_PAUSE_SECONDS = 30.0


def sample_grid(
    lat: float, lon: float, radius_m: float = DEFAULT_RADIUS_M
) -> List[Tuple[float, float]]:
    """Return a 3x3 grid of (lat, lon) points centered on (lat, lon)."""
    dlat = radius_m / METERS_PER_DEG_LAT
    cos_lat = max(math.cos(math.radians(lat)), 0.01)
    dlon = radius_m / (METERS_PER_DEG_LAT * cos_lat)
    points: List[Tuple[float, float]] = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            points.append((round(lat + dy * dlat, 6), round(lon + dx * dlon, 6)))
    return points


def fetch_elevations_batch(
    points: Sequence[Tuple[float, float]], timeout: int = 20
) -> List[Optional[float]]:
    """Query Open-Meteo Elevation API for up to 100 (lat, lon) points with 429 backoff."""
    if not points:
        return []
    lats = ",".join(f"{lat:.6f}" for lat, _ in points)
    lons = ",".join(f"{lon:.6f}" for _, lon in points)
    for attempt in range(4):
        try:
            data = _get_json(
                OPEN_METEO_ELEVATION_URL,
                {"latitude": lats, "longitude": lons},
                timeout=timeout,
                attempts=1,
            )
            break
        except RuntimeError as exc:
            if "HTTP 429" in str(exc) and attempt < 3:
                wait = RATE_LIMIT_PAUSE_SECONDS * (attempt + 1)
                print(
                    f"  [WAIT] Open-Meteo rate limit (HTTP 429), sleeping {int(wait)}s...",
                    flush=True,
                )
                time.sleep(wait)
                continue
            raise
    raw = data.get("elevation") if isinstance(data, dict) else None
    if not isinstance(raw, list) or len(raw) != len(points):
        raise RuntimeError("open-meteo elevation response length mismatch")
    out: List[Optional[float]] = []
    for item in raw:
        if item is None:
            out.append(None)
            continue
        try:
            val = float(item)
            out.append(val if math.isfinite(val) and val > -1000.0 else None)
        except (TypeError, ValueError):
            out.append(None)
    return out


def classify_hilliness(avg_grade_pct: float, relief_m: float) -> str:
    """Plain-language hilliness label for mobility planning."""
    if avg_grade_pct < 2.0 and relief_m < 15.0:
        return "Mostly flat"
    if avg_grade_pct < 4.0 and relief_m < 35.0:
        return "Gentle slopes"
    if avg_grade_pct < 7.0:
        return "Moderately hilly"
    return "Hilly / steep"


def compute_terrain_metrics(
    elevations_3x3: List[Optional[float]], radius_m: float = DEFAULT_RADIUS_M
) -> Optional[Dict[str, Any]]:
    """Compute elevation relief, average/max adjacent grade %, and hilliness label."""
    valid = [e for e in elevations_3x3 if e is not None]
    if len(valid) < 5:
        return None

    min_e = min(valid)
    max_e = max(valid)
    relief = max_e - min_e

    # Adjacent horizontal/vertical pairs in the 3x3 grid are `radius_m` apart
    grades: List[float] = []
    if len(elevations_3x3) == 9 and radius_m > 0:
        for r in range(3):
            for c in range(3):
                here = elevations_3x3[r * 3 + c]
                if here is None:
                    continue
                for nr, nc in ((r, c + 1), (r + 1, c)):
                    if nr < 3 and nc < 3:
                        neighbor = elevations_3x3[nr * 3 + nc]
                        if neighbor is not None:
                            grades.append(abs(neighbor - here) / radius_m * 100.0)

    avg_grade = sum(grades) / len(grades) if grades else 0.0
    max_grade = max(grades) if grades else 0.0
    return {
        "elevation_min_m": round(min_e, 1),
        "elevation_max_m": round(max_e, 1),
        "elevation_relief_m": round(relief, 1),
        "avg_grade_percent": round(avg_grade, 1),
        "max_grade_percent": round(max_grade, 1),
        "hilliness_label": classify_hilliness(avg_grade, relief),
        "radius_m": int(radius_m),
        "source": "Open-Meteo Elevation (Copernicus DEM)",
    }


def _coords_for(
    row: Dict[str, Any], scorecard: Optional[Dict[str, Any]]
) -> Optional[Tuple[float, float]]:
    lat = row.get("lat") if row.get("lat") is not None else (scorecard or {}).get("lat")
    lon = row.get("lon") if row.get("lon") is not None else (scorecard or {}).get("lon")
    if lat is None or lon is None:
        return None
    return float(lat), float(lon)


def _has_terrain(row: Dict[str, Any]) -> bool:
    info = row.get("accessibility_info")
    if not isinstance(info, dict):
        return False
    city = info.get("city_overview")
    return isinstance(city, dict) and bool(city.get("terrain"))


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Compute campus terrain hilliness via Open-Meteo Elevation API."
    )
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--limit", type=int, default=10)
    amount.add_argument("--all", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--real-tables", action="store_true")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Recompute even for colleges that already have terrain data.",
    )
    parser.add_argument("--radius-m", type=int, default=DEFAULT_RADIUS_M)
    args = parser.parse_args()

    table = get_table_name("colleges")
    if args.apply and table == "colleges" and not args.real_tables:
        parser.error(
            "this would change the real colleges table. Add --real-tables to "
            "confirm, or set USE_TEST_TABLES=true."
        )

    supabase = get_supabase()
    all_rows = load_colleges(supabase, table)
    rows = [r for r in all_rows if args.refresh or not _has_terrain(r)]
    print(f"{len(all_rows)} colleges in `{table}`, {len(rows)} to measure.")
    if not args.all:
        rows = rows[: args.limit]

    counts: Counter[str] = Counter()
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Cache metrics by rounded ~1 km coordinate cell (0.01 deg) so nearby campuses
    # in the same city share one elevation lookup instead of repeating requests.
    cell_cache: Dict[Tuple[float, float], Optional[Dict[str, Any]]] = {}

    for start in range(0, len(rows), SCORECARD_BATCH_SIZE):
        batch = rows[start : start + SCORECARD_BATCH_SIZE]
        need_coords = [
            r for r in batch if r.get("lat") is None or r.get("lon") is None
        ]
        schools = find_scorecard_schools(need_coords) if need_coords else {}

        source_rows: List[Dict[str, Any]] = []
        to_fetch: List[Tuple[str, Tuple[float, float], Tuple[float, float]]] = []
        for row in batch:
            slug = row["slug"]
            coords = _coords_for(row, schools.get(slug))
            if not coords:
                counts["SKIP"] += 1
                continue
            cell = (round(coords[0], 2), round(coords[1], 2))
            if cell in cell_cache:
                cached = cell_cache[cell]
                if not cached:
                    counts["SKIP"] += 1
                else:
                    source_rows.append(
                        {
                            "college_slug": slug,
                            "data": cached,
                            "source_url": ELEVATION_SOURCE_URL,
                            "collected_at": collected_at,
                        }
                    )
                    counts["OK" if args.apply else "DRY"] += 1
            else:
                to_fetch.append((slug, coords, cell))

        for sub in range(0, len(to_fetch), COLLEGES_PER_ELEVATION_BATCH):
            chunk = to_fetch[sub : sub + COLLEGES_PER_ELEVATION_BATCH]
            all_pts: List[Tuple[float, float]] = []
            for _slug, (lat, lon), _cell in chunk:
                all_pts.extend(sample_grid(lat, lon, radius_m=args.radius_m))
            try:
                elevations = fetch_elevations_batch(all_pts)
            except Exception as exc:
                for slug, _, _ in chunk:
                    counts["ERROR"] += 1
                    print(f"  [ERROR] {slug}: {exc}", flush=True)
                continue

            for idx, (slug, _, cell) in enumerate(chunk):
                slice_9 = elevations[idx * 9 : (idx + 1) * 9]
                metrics = compute_terrain_metrics(slice_9, radius_m=args.radius_m)
                cell_cache[cell] = metrics
                if not metrics:
                    counts["SKIP"] += 1
                    continue
                source_rows.append(
                    {
                        "college_slug": slug,
                        "data": metrics,
                        "source_url": ELEVATION_SOURCE_URL,
                        "collected_at": collected_at,
                    }
                )
                counts["OK" if args.apply else "DRY"] += 1
            time.sleep(REQUEST_PAUSE_SECONDS)

        if args.apply and source_rows:
            save_source(supabase, "terrain", source_rows)
            merge_sources(supabase)
        print(
            f"{min(start + len(batch), len(rows))}/{len(rows)} done "
            f"(ok={counts['OK']}, dry={counts['DRY']}, skip={counts['SKIP']}, err={counts['ERROR']})",
            flush=True,
        )

    print("Finished:", ", ".join(f"{k} {v}" for k, v in counts.items()) or "nothing")
    return 1 if counts["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
