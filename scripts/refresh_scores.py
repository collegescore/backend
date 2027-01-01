"""Recompute college aggregate scores.

Modes:
  - Default (no flags): recompute every college with a rejected review (post-migration 005).
  - --due: recompute every college with pending review updates whose weekly window has elapsed
           (run on a weekly cron schedule for batched-or-weekly aggregate refreshes).
  - --all: recompute every college that has any review.

Uses the test tables unless USE_TEST_TABLES=false.

    python -m scripts.refresh_scores --due
"""

import argparse
from dotenv import load_dotenv

from app.db import get_supabase, get_table_name
from app.services.review_service import ReviewService


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Recompute college aggregate scores.")
    parser.add_argument(
        "--due",
        action="store_true",
        help="Refresh colleges with pending review updates due for weekly aggregation.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Refresh every college that has at least one review.",
    )
    args = parser.parse_args()

    if args.due:
        refreshed = ReviewService.refresh_due_colleges()
        for slug in refreshed:
            print(f"due refresh: {slug}")
        if not refreshed:
            print("No colleges due for refresh.")
        return

    table = get_table_name("reviews")
    query = get_supabase().table(table).select("college_slug")
    if not args.all:
        query = query.eq("rejected", True)
    for slug in sorted({row["college_slug"] for row in query.execute().data}):
        ReviewService.refresh_college_scores(slug)
        print(f"{table}: {slug}")


if __name__ == "__main__":
    main()
