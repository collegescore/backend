"""
Docstring for backend.app.routes.reviews
"""

import logging

from fastapi import APIRouter, HTTPException, status, Depends
from app.privacy import get_privacy_config
from app.services.review_service import ReviewService
from app.schemas.review_schema import (
    MyReviewItem,
    ReviewAnswers,
    ReviewResponse,
    ReviewStructure,
    ReviewRequest,
    ReviewURLParams,
    UpdateMyReviewRequest,
)

# utility that helps decodes the JWT token from the Authorization header and extracts the user ID,
# which is then used to associate the review with the correct user in the database.
from app.utils.auth import get_current_user_id

router = APIRouter()
logger = logging.getLogger(__name__)
"""
Adding a review:

When a user submits a review, the review is added to the reviews table in the database.
The college database should then update the average rating for the college based on the new review.
"""


@router.post("/reviews", response_model=ReviewResponse)
async def add_review(
    review: ReviewAnswers, user_id: str = Depends(get_current_user_id)
):  # <-- pydantic in schema validate expected input
    """Submit a new review"""
    # At this point, the review data has been validated by the schema
    # If validation failed, FastAPI will automatically return a 422 Unprocessable Entity response
    """
    Frontend sends the answers in the request body as JSON
        "answers": {
            "college_slug": "example-college",
            "campus_safety": 4,
        }
    This route receives the review data and passes it to the service layer for processing.
    The service layer will then sanitize the data and pass to the model to insert it into the database.
    """
    try:
        # Pass to service layer to handle business logic of actual submit
        result = ReviewService.submit_review(review, user_id)

        return result  # return success response and review ID

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.exception("Failed to submit review")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


"""
Getting reviews for the college page:

The /college/[slug] page displays all reviews for a specific college.
Get all reviews from the review table for the specific college and display them on the page.
"""


@router.get("/colleges/{slug}/reviews", response_model=list[ReviewStructure])
async def get_college_reviews_by_slug(
    slug: str,
    url: ReviewURLParams = Depends(),
):
    criteria = ReviewRequest(
        college_slug=slug, **url.model_dump()
    )  # combine path param and query params
    try:
        return ReviewService.get_reviews_by_college(criteria)
    except ValueError:
        return []
    except Exception as e:
        logger.exception("Failed to fetch college reviews by slug")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


"""
Getting the number of reviews for a specific college
"""


@router.get("/privacy-config")
async def privacy_config():
    """Return active privacy thresholds and batching parameters for the frontend."""
    return get_privacy_config()


@router.get("/colleges/{slug}/reviews/count", response_model=int)
async def get_college_reviews_count(slug: str):
    """Get the published (batched) number of reviews for a specific college"""
    try:
        count = ReviewService.get_published_num_reviews(slug)
        return count
    except Exception as e:
        logger.exception("Failed to fetch college reviews count")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get("/me/reviews", response_model=list[MyReviewItem])
async def get_my_reviews(user_id: str = Depends(get_current_user_id)):
    """List the signed-in user's own reviews and their sharing settings."""
    try:
        return ReviewService.get_my_reviews(user_id)
    except Exception as e:
        logger.exception("Failed to fetch user's reviews")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.patch("/me/reviews/{review_id}", response_model=MyReviewItem)
async def update_my_review(
    review_id: str,
    body: UpdateMyReviewRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Update visibility or identity-sharing settings on the signed-in user's own review."""
    try:
        return ReviewService.update_my_review(
            user_id=user_id,
            review_id=review_id,
            visibility=body.visibility,
            share_identities=body.share_identities,
            disability_visibility=body.disability_visibility,
            other_identities_visibility=body.other_identities_visibility,
        )
    except ValueError as e:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(e).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(e))
    except Exception as e:
        logger.exception("Failed to update user's review")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.delete("/me/reviews/{review_id}")
async def delete_my_review(
    review_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """Permanently delete one of the signed-in user's own reviews."""
    try:
        return ReviewService.delete_my_review(user_id=user_id, review_id=review_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.exception("Failed to delete user's review")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )
