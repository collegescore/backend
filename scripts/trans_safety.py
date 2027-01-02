"""Load state-level transgender safety & policy data into `state_trans_safety`.

Reads a CSV with up to 51 rows (US states + DC):
  Columns: state, map_tier, map_score, erin_adult_tier, erin_youth_tier,
           erin_url, notes, as_of

Either MAP (`map_tier`) or Erin in the Morning (`erin_adult_tier` / `erin_youth_tier`)
may be provided independently, or both together.

Examples:
    python -m scripts.trans_safety --init-template ../community_files/state_trans_safety.csv
    python -m scripts.trans_safety ../community_files/state_trans_safety.csv
    USE_TEST_TABLES=false python -m scripts.trans_safety ../community_files/state_trans_safety.csv --apply --real-tables
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402

MAP_BASE_URL = "https://mapresearch.org/equality-profiles/"
ERIN_DEFAULT_URL = "https://www.erininthemorning.com/"

# The 6 MAP Equality Map pages most directly relevant to college students (ages 18+)
_MAP_HTML_TOPICS: List[Tuple[str, str]] = [
    ("bathrooms", "bans on transgender people using public bathrooms"),
    ("healthcare_shield", "transgender health care"),
    ("nondiscrimination", "nondiscrimination laws"),
    ("identity_documents", "identity document laws"),
    ("regulating_gender", "regulating gender to allow discrimination"),
    ("sports", "bans on transgender youth participation in sports"),
]

_MAP_LINK_RE = re.compile(
    r'href="https://mapresearch\.org/equality-profiles/([a-z]{2})/"[^>]*aria-label="([^"]+)"'
)

US_STATES = (
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "DC",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
)
_VALID_STATES = set(US_STATES)

MAP_TIERS = {"high", "medium", "fair", "low", "negative", ""}
ERIN_TIERS = {
    "safest",
    "low_risk",
    "moderate_risk",
    "high_risk",
    "worst",
    "do_not_travel",
    "",
}

CSV_FIELDS = [
    "state",
    "map_tier",
    "map_score",
    "erin_adult_tier",
    "erin_youth_tier",
    "erin_url",
    "notes",
    "as_of",
]


def write_template(path: Path, as_of: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for st in US_STATES:
            writer.writerow(
                {
                    "state": st,
                    "map_tier": "",
                    "map_score": "",
                    "erin_adult_tier": "",
                    "erin_youth_tier": "",
                    "erin_url": ERIN_DEFAULT_URL,
                    "notes": "",
                    "as_of": as_of,
                }
            )


def build_state_rows(records: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Validate and build `state_trans_safety` rows from CSV records."""
    rows: List[Dict[str, Any]] = []
    seen = set()
    for rec in records:
        state = (rec.get("state") or "").strip().upper()
        if not state:
            continue
        if state not in _VALID_STATES:
            raise ValueError(f"Unknown US state code: {state!r}")
        if state in seen:
            raise ValueError(f"Duplicate state row: {state!r}")
        seen.add(state)

        map_tier = (rec.get("map_tier") or "").strip().lower().replace(" ", "_")
        if map_tier not in MAP_TIERS:
            raise ValueError(f"{state}: invalid map_tier {map_tier!r}")
        erin_adult = (
            (rec.get("erin_adult_tier") or "").strip().lower().replace(" ", "_")
        )
        erin_youth = (
            (rec.get("erin_youth_tier") or "").strip().lower().replace(" ", "_")
        )
        if erin_adult not in ERIN_TIERS or erin_youth not in ERIN_TIERS:
            raise ValueError(
                f"{state}: invalid erin tier ({erin_adult!r}, {erin_youth!r})"
            )
        if not map_tier and not erin_adult and not erin_youth:
            continue  # Unfilled template row

        data: Dict[str, Any] = {}
        if map_tier:
            data["map_tier"] = map_tier
            data["map_url"] = f"{MAP_BASE_URL}{state}"
            raw_score = (rec.get("map_score") or "").strip()
            if raw_score:
                data["map_score"] = float(raw_score)
        if erin_adult:
            data["erin_adult_tier"] = erin_adult
        if erin_youth:
            data["erin_youth_tier"] = erin_youth
        if erin_adult or erin_youth:
            erin_url = (rec.get("erin_url") or ERIN_DEFAULT_URL).strip()
            if not erin_url.startswith(("https://", "http://")):
                raise ValueError(
                    f"{state}: erin_url must start with http:// or https://"
                )
            data["erin_url"] = erin_url
        notes = (rec.get("notes") or "").strip()
        if notes:
            data["notes"] = notes

        as_of = date.fromisoformat((rec.get("as_of") or "").strip())
        rows.append(
            {
                "state": state,
                "data": data,
                "collected_at": f"{as_of.isoformat()}T12:00:00+00:00",
            }
        )
    return rows


def parse_map_html_page(html: str) -> Dict[str, str]:
    """Extract {STATE: policy_description} from one saved MAP Equality Map HTML page.

    Preserves any secondary court-ruling or enforcement marker notes from MAP's SVG.
    """
    per_state: Dict[str, List[str]] = {}
    for raw_st, raw_label in _MAP_LINK_RE.findall(html):
        st = raw_st.upper()
        if st not in _VALID_STATES:
            continue
        label = " ".join(unescape(raw_label).split())
        # Strip leading "Washington - " state prefix
        if " - " in label:
            label = label.split(" - ", 1)[1].strip()
        items = per_state.setdefault(st, [])
        if label and label not in items:
            items.append(label)
    return {
        st: " ".join(f"{t.rstrip('.')}." for t in parts)
        for st, parts in per_state.items()
    }


def load_maps_folder(folder: Path, as_of: date) -> List[Dict[str, Any]]:
    """Parse college-relevant MAP HTML pages from `folder` into `state_trans_safety` rows."""
    by_state: Dict[str, Dict[str, str]] = {}
    matched_files: List[str] = []
    for path in sorted(folder.glob("*.htm*")):
        if not path.is_file():
            continue
        low = path.name.lower()
        # Skip Local Nondiscrimination Ordinances when matching Nondiscrimination Laws
        if "local nondiscrimination" in low or "child welfare" in low:
            continue
        topic_key = next(
            (key for key, needle in _MAP_HTML_TOPICS if needle in low), None
        )
        if not topic_key:
            continue
        matched_files.append(f"{topic_key}={path.name}")
        parsed = parse_map_html_page(path.read_text(encoding="utf-8", errors="replace"))
        for st, desc in parsed.items():
            by_state.setdefault(st, {})[topic_key] = desc

    if not matched_files:
        return []

    collected_at = f"{as_of.isoformat()}T12:00:00+00:00"
    rows: List[Dict[str, Any]] = []
    for st in sorted(by_state):
        rows.append(
            {
                "state": st,
                "data": {
                    "map_url": f"{MAP_BASE_URL}{st.lower()}/",
                    "policies": by_state[st],
                },
                "collected_at": collected_at,
            }
        )
    return rows


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Load state-level trans safety & policy ratings into Supabase."
    )
    parser.add_argument("csv_file", nargs="?", type=Path, help="Input CSV path.")
    parser.add_argument(
        "--maps-folder",
        type=Path,
        help="Parse saved Movement Advancement Project HTML pages from a folder.",
    )
    parser.add_argument(
        "--as-of",
        default=date.today().isoformat(),
        help="Source date YYYY-MM-DD when using --maps-folder (default: today).",
    )
    parser.add_argument(
        "--init-template",
        type=Path,
        help="Write a blank 51-state template CSV and exit.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--real-tables", action="store_true")
    args = parser.parse_args()

    if args.init_template:
        write_template(args.init_template, date.today().isoformat())
        print(f"Wrote 51-state template to {args.init_template}.")
        return 0

    if not args.csv_file and not args.maps_folder:
        parser.error("Provide a CSV file, --maps-folder, or --init-template.")

    table = get_table_name("state_trans_safety")
    if args.apply and table == "state_trans_safety" and not args.real_tables:
        parser.error(
            "this would change the real state_trans_safety table. Add --real-tables "
            "to confirm, or set USE_TEST_TABLES=true."
        )

    rows_by_state: Dict[str, Dict[str, Any]] = {}
    if args.maps_folder:
        for row in load_maps_folder(args.maps_folder, date.fromisoformat(args.as_of)):
            rows_by_state[row["state"]] = row

    if args.csv_file:
        with args.csv_file.open(newline="", encoding="utf-8-sig") as handle:
            records = list(csv.DictReader(handle))
        for row in build_state_rows(records):
            existing = rows_by_state.get(row["state"])
            if existing:
                existing["data"] = {**existing["data"], **row["data"]}
                existing["collected_at"] = max(
                    existing["collected_at"], row["collected_at"]
                )
            else:
                rows_by_state[row["state"]] = row

    rows = [rows_by_state[st] for st in sorted(rows_by_state)]
    print(f"Prepared {len(rows)} state rows.")

    if args.apply and rows:
        get_supabase().table(table).upsert(rows).execute()
        print(f"Saved {len(rows)} rows to `{table}`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
