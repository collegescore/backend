"""Work out the scores again for every college that has a rejected review.

Run once after migration 005. Uses the test tables unless USE_TEST_TABLES=false.

    python -m scripts.refresh_scores
"""

from dotenv import load_dotenv

from app.db import get_supabase, get_table_name
from app.services.review_service import ReviewService


def main() -> None:
    load_dotenv()
    table = get_table_name("reviews")
    query = get_supabase().table(table).select("college_slug").eq("rejected", True)
    for slug in sorted({row["college_slug"] for row in query.execute().data}):
        ReviewService.refresh_college_scores(slug)
        print(f"{table}: {slug}")


if __name__ == "__main__":
    main()
