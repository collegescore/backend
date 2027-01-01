"""Jobs that Vercel runs on a schedule. The times are in vercel.json."""

import os
import secrets
from typing import List

from fastapi import APIRouter, Depends, Header, HTTPException

from app.services.review_service import ReviewService


def require_cron_secret(authorization: str = Header("")) -> None:
    """Vercel sends CRON_SECRET with each run. If it is not set, refuse everyone."""
    secret = os.getenv("CRON_SECRET", "")
    expected = f"Bearer {secret}".encode()
    if not secret or not secrets.compare_digest(authorization.encode(), expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


router = APIRouter(
    prefix="/cron",
    dependencies=[Depends(require_cron_secret)],
    include_in_schema=False,
)


@router.get("/refresh-scores")
def refresh_scores() -> dict[str, List[str]]:
    """Publish changes that have waited for the full refresh window.

    Safe to run twice: a college that was just refreshed is no longer due.
    """
    return {"refreshed": ReviewService.refresh_due_colleges()}
