from datetime import datetime, timezone
from typing import Any, Dict, List

from app.models.review_model import ReviewModel
from app.schemas.admin_schema import ApprovalDecision
from app.services.review_service import ReviewService

# Each written answer: the column that shows it, and the columns with its text
WRITTEN_ANSWERS = {
    "experience": ("show_experience", ["experience_text"]),
    "accommodations": ("show_accommodations", ["share_accommodations"]),
    "challenges": ("show_challenges", ["share_challenges"]),
    "positive": ("show_positive", ["share_positive"]),
    "groups": ("show_groups", ["share_community_groups"]),
    "identity": (
        "show_identity_text",
        ["race_ethnicity_text", "disability_identity", "lgbtq_identity"],
    ),
}
TEXT_COLUMNS = [c for _, columns in WRITTEN_ANSWERS.values() for c in columns]


class ModerationService:
    """Approval of written answers before they are published"""

    @staticmethod
    def list_reviews(decided: bool) -> List[Dict[str, Any]]:
        rows = ReviewModel().get_reviews_with_text(TEXT_COLUMNS, decided)
        reviews = [ModerationService._format(row) for row in rows]
        return [review for review in reviews if review["answers"]]

    @staticmethod
    def decide(review_id: str, decision: ApprovalDecision, admin_id: str) -> None:
        """Show the chosen answers and hide the others. With none, reject the review."""
        changes: Dict[str, Any] = {
            column: answer in decision.show
            for answer, (column, _) in WRITTEN_ANSWERS.items()
        }
        changes["reviewed_by_mod"] = True
        changes["moderated_at"] = datetime.now(timezone.utc).isoformat()
        changes["moderated_by"] = admin_id
        changes["rejected"] = not decision.show
        changes["hidden_reason"] = decision.reason
        changes["hidden_note"] = decision.note
        review = ReviewModel().update_review(review_id, changes)
        # Queue a batched refresh when a review is rejected so moderation cannot bypass batching
        if changes["rejected"]:
            ReviewService.record_college_review_change(review["college_slug"])

    @staticmethod
    def _format(row: Dict[str, Any]) -> Dict[str, Any]:
        answers = []
        for answer, (show_column, text_columns) in WRITTEN_ANSWERS.items():
            texts = [str(row.get(c) or "").strip() for c in text_columns]
            texts = [text for text in texts if text]
            if texts:
                shown = bool(row.get(show_column))
                answers.append({"answer": answer, "texts": texts, "shown": shown})
        return {
            "id": str(row["id"]),
            "college_slug": row["college_slug"],
            "created_at": row.get("created_at"),
            "relationship": row.get("relationship_to_university"),
            "answers": answers,
            "reason": row.get("hidden_reason"),
            "note": row.get("hidden_note"),
        }
