from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.actions import resolve_action
from core.db import get_db, load
from core.models import ActionRecord, ActionStatus


router = APIRouter(prefix="/api/approvals")


class Review(BaseModel):
    approved: bool
    reviewer: str = Field(min_length=1)


@router.get("", response_model=list[ActionRecord])
def pending_approvals():
    rows = get_db().actions.find({"status": ActionStatus.PENDING.value})
    return [load(ActionRecord, row) for row in rows]


@router.post("/{action_id}", response_model=ActionRecord)
def review_action(action_id: str, review: Review):
    try:
        return resolve_action(action_id, approved=review.approved, reviewer=review.reviewer)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown action.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
