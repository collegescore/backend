from datetime import datetime, timezone
from typing import Any, Dict, List

from app.models.college_access_model import CollegeAccessModel
from app.models.college_model import CollegeModel
from app.schemas.college_access_schema import CollegeAccessRequest, CollegeDetails


class CollegeAccessService:
    """Lets approved college staff update their own college's information"""

    @staticmethod
    def get_status(user_id: str, slug: str) -> str:
        return CollegeAccessModel().get_status(user_id, slug) or "none"

    @staticmethod
    def request_access(
        user_id: str, email: str, slug: str, request: CollegeAccessRequest
    ) -> str:
        CollegeModel().get_college_by_slug(slug)  # Raises ValueError if unknown
        CollegeAccessModel().add_request(
            {
                "user_id": user_id,
                "college_slug": slug,
                "email": email,
                "role": request.role,
                "note": (request.note or "").strip() or None,
            }
        )
        return CollegeAccessService.get_status(user_id, slug)

    @staticmethod
    def update_college(user_id: str, slug: str, details: CollegeDetails) -> None:
        if CollegeAccessService.get_status(user_id, slug) != "approved":
            raise PermissionError("You cannot update this college")
        # Empty details are saved as null, so that older values stay hidden
        CollegeAccessModel().add_update(slug, details.model_dump(), user_id)

    @staticmethod
    def list_requests(decided: bool) -> List[Dict[str, Any]]:
        return CollegeAccessModel().get_requests(decided)

    @staticmethod
    def decide(request_id: str, approve: bool, admin_id: str) -> None:
        CollegeAccessModel().decide(
            request_id,
            {
                "status": "approved" if approve else "declined",
                "decided_at": datetime.now(timezone.utc).isoformat(),
                "decided_by": admin_id,
            },
        )

    @staticmethod
    def list_updates() -> List[Dict[str, Any]]:
        seen = set()
        model = CollegeAccessModel()
        updates = model.get_updates()
        people = sorted({u["updated_by"] for u in updates if u["updated_by"]})
        emails = model.get_emails(people) if people else {}
        for update in updates:
            update["updated_by"] = emails.get(update["updated_by"])
            update["is_latest"] = update["college_slug"] not in seen
            seen.add(update["college_slug"])
        return updates

    @staticmethod
    def undo(update_id: int, admin_id: str) -> None:
        """Repeat the college's previous update, in a new row"""
        model = CollegeAccessModel()
        slug = model.get_update_slug(update_id)
        if not slug:
            raise LookupError("Update not found")
        recent = model.get_updates(slug, limit=2)
        if recent[0]["id"] != update_id:
            raise ValueError("Only a college's latest update can be undone")
        # With no previous update, the site shows our other sources again
        previous = recent[1] if len(recent) > 1 else {"data": {}}
        extra = {k: previous[k] for k in ("provided_at",) if k in previous}
        model.add_update(slug, previous["data"], admin_id, undoes=update_id, **extra)
