"""Check homepage & DSO link health and ingest automated axe-core WCAG audits.

Supports three workflows:
1. `--links-only`: Pure-Python HTTP check of each college's homepage (`website_url`)
   and Disability Services page (`dso_url`), recording HTTP status and redirects.
2. `--export-targets targets.json`: Exports `{slug, homepage_url, dso_url}` for
   `frontend/scripts/scan-a11y.mjs` (Playwright + `@axe-core/playwright`).
3. `--audit-file results.json`: Ingests the JSON output from `scan-a11y.mjs` into
   `college_web_accessibility`.

Safe by default: previews without writing unless `--apply` is passed, and refuses
to write to the real tables unless `--real-tables` is passed too.

Examples:
    python -m scripts.web_accessibility --links-only --limit 20
    python -m scripts.web_accessibility --export-targets /tmp/a11y-targets.json --limit 50
    node ../frontend/scripts/scan-a11y.mjs /tmp/a11y-targets.json /tmp/a11y-results.json
    USE_TEST_TABLES=false python -m scripts.web_accessibility --audit-file /tmp/a11y-results.json --apply --real-tables
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import get_supabase, get_table_name  # noqa: E402
from scripts.college_sources import save_source  # noqa: E402
from scripts.crosswalk.enrich_colleges import load_colleges  # noqa: E402

AXE_SOURCE_URL = "https://www.deque.com/axe/"
WORKERS = 8
USER_AGENT = "CollegeScoreA11yCheck/1.0 (+https://collegescore.org)"


def extract_urls(row: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Extract homepage and DSO URLs from a Supabase college row."""
    summary = row.get("university_summary")
    homepage: Optional[str] = None
    if isinstance(summary, dict) and summary.get("website_url"):
        homepage = str(summary["website_url"]).strip()
    elif row.get("inst_url"):
        homepage = str(row["inst_url"]).strip()

    info = row.get("accessibility_info")
    dso_url: Optional[str] = None
    if isinstance(info, dict) and info.get("dso_url"):
        dso_url = str(info["dso_url"]).strip()

    def clean(u: Optional[str]) -> Optional[str]:
        if not u:
            return None
        if not u.startswith(("http://", "https://")):
            return f"https://{u}"
        return u

    return {"homepage_url": clean(homepage), "dso_url": clean(dso_url)}


def check_url_health(url: str, timeout: int = 15) -> Dict[str, Any]:
    """Check whether a URL responds cleanly and record any redirect."""
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        return {
            "url": url,
            "final_url": resp.url,
            "status": resp.status_code,
            "ok": 200 <= resp.status_code < 400,
        }
    except requests.RequestException as exc:
        return {
            "url": url,
            "final_url": None,
            "status": None,
            "ok": False,
            "error": type(exc).__name__,
        }


def normalize_page_audit(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate and normalize one page result from scan-a11y.mjs or check_url_health."""
    url = (raw.get("url") or "").strip()
    if not url:
        return None
    result: Dict[str, Any] = {
        "url": url,
        "ok": bool(raw.get("ok")),
    }
    if raw.get("final_url"):
        result["final_url"] = str(raw["final_url"])
    if isinstance(raw.get("status"), int):
        result["status"] = raw["status"]
    if raw.get("error"):
        result["error"] = str(raw["error"])

    for key in ("violations_total", "critical", "serious", "moderate", "minor"):
        if isinstance(raw.get(key), int):
            result[key] = raw[key]
    if isinstance(raw.get("top_issues"), list):
        result["top_issues"] = [str(item) for item in raw["top_issues"][:5]]
    return result


def build_audit_source_rows(
    records: List[Dict[str, Any]], collected_at: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Build `college_web_accessibility` rows from scan-a11y.mjs JSON records."""
    ts = collected_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    for rec in records:
        slug = (rec.get("slug") or "").strip()
        if not slug:
            continue
        data: Dict[str, Any] = {}
        if isinstance(rec.get("homepage"), dict):
            hp = normalize_page_audit(rec["homepage"])
            if hp:
                data["homepage"] = hp
        if isinstance(rec.get("dso"), dict):
            dso = normalize_page_audit(rec["dso"])
            if dso:
                data["dso"] = dso
        if not data:
            continue
        rows.append(
            {
                "college_slug": slug,
                "data": data,
                "source_url": AXE_SOURCE_URL,
                "collected_at": rec.get("checked_at") or ts,
            }
        )
    return rows


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Check homepage/DSO links or ingest axe-core WCAG audit results."
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--links-only",
        action="store_true",
        help="Run pure-Python HTTP liveness checks on homepage and DSO URLs.",
    )
    action.add_argument(
        "--export-targets",
        type=Path,
        help="Export targets JSON for frontend/scripts/scan-a11y.mjs.",
    )
    action.add_argument(
        "--audit-file",
        type=Path,
        help="Ingest JSON results produced by frontend/scripts/scan-a11y.mjs.",
    )
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--limit", type=int, default=20)
    amount.add_argument("--all", action="store_true")
    parser.add_argument(
        "--dso-only",
        action="store_true",
        help="When exporting or checking links, only include colleges with a dso_url.",
    )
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

    if args.audit_file:
        raw_records = json.loads(args.audit_file.read_text(encoding="utf-8"))
        rows = build_audit_source_rows(raw_records)
        print(f"Prepared {len(rows)} web_accessibility rows from {args.audit_file}.")
        if args.apply and rows:
            save_source(get_supabase(), "web_accessibility", rows)
            print(
                f"Saved {len(rows)} rows to {get_table_name('college_web_accessibility')}."
            )
        return 0

    supabase = get_supabase()
    colleges = load_colleges(supabase, table)
    targets = []
    for row in colleges:
        urls = extract_urls(row)
        if args.dso_only and not urls["dso_url"]:
            continue
        if urls["homepage_url"] or urls["dso_url"]:
            targets.append({"slug": row["slug"], **urls})
    if not args.all:
        targets = targets[: args.limit]

    if args.export_targets:
        args.export_targets.write_text(json.dumps(targets, indent=2), encoding="utf-8")
        print(f"Exported {len(targets)} targets to {args.export_targets}.")
        return 0

    # --links-only
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    counts: Counter[str] = Counter()
    results: List[Dict[str, Any]] = []

    def check_one(t: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {"slug": t["slug"], "checked_at": collected_at}
        if t.get("homepage_url"):
            out["homepage"] = check_url_health(t["homepage_url"])
        if t.get("dso_url"):
            out["dso"] = check_url_health(t["dso_url"])
        return out

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(check_one, t) for t in targets]
        for fut in as_completed(futures):
            rec = fut.result()
            results.append(rec)
            dso = rec.get("dso")
            if dso:
                counts["dso_ok" if dso["ok"] else "dso_broken"] += 1
            hp = rec.get("homepage")
            if hp:
                counts["hp_ok" if hp["ok"] else "hp_broken"] += 1

    rows = build_audit_source_rows(results, collected_at=collected_at)
    print(
        f"Checked {len(rows)} colleges "
        f"(dso_ok={counts['dso_ok']}, dso_broken={counts['dso_broken']}, "
        f"hp_ok={counts['hp_ok']}, hp_broken={counts['hp_broken']})."
    )
    if args.apply and rows:
        save_source(supabase, "web_accessibility", rows)
        print(f"Saved {len(rows)} rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
