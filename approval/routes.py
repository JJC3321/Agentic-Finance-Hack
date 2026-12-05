import os
import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.actions import resolve_action
from core.db import get_db, load
from core.models import ActionRecord, ActionStatus
from approval.oasis import OasisUnavailable, send_review


router = APIRouter(prefix="/api/approvals")


class Review(BaseModel):
    approved: bool
    reviewer: str = Field(min_length=1)


class OasisHandoff(BaseModel):
    operator_token: str = ""


@router.get("", response_model=list[ActionRecord])
def pending_approvals():
    rows = get_db().actions.find({"status": ActionStatus.PENDING.value})
    return [load(ActionRecord, row) for row in rows]


@router.get("/context")
def dashboard_context():
    """Display metadata only: policy and financial totals stay in the core."""
    db = get_db()
    invoices = list(db.invoices.find())
    oasis_requests = {
        row["_id"].removeprefix("oasis-request-"): {
            "status": row.get("status"), "url": row.get("url"),
        }
        for row in db.agent_state.find({"_id": {"$regex": "^oasis-request-"}})
    }
    return {
        "customers": {row["_id"]: {"name": row["name"]} for row in db.customers.find()},
        "invoices": {row["_id"]: {"amount_cents": row["amount_cents"]} for row in invoices},
        "actions": {row["_id"]: load(ActionRecord, row) for row in db.actions.find()},
        "total_receivable_cents": sum(row["amount_cents"] for row in invoices),
        "invoice_count": len(invoices),
        "action_count": db.actions.count_documents({}),
        "blocked_count": db.actions.count_documents({"status": "blocked", "decision.fraud_amount": {"$gt": 0}}),
        "oasis_requests": oasis_requests,
        "integrations": [
            {"name": "MongoDB", "status": "connected" if os.getenv("MONGODB_URI") else "local", "detail": "Atlas system of record" if os.getenv("MONGODB_URI") else "In-memory MongoDB mock; data resets on restart"},
            {"name": "Archil", "status": "configured" if os.getenv("ARCHIL_API_KEY") else "local", "detail": "Attachment inspection; inspect the sandbox evidence for execution provider"},
            {"name": "Oasis", "status": "connected" if oasis_requests else "configured" if os.getenv("OASIS_API_KEY") else "unconfigured", "detail": "Human review teammate handoff" if os.getenv("OASIS_API_KEY") else "Local human fallback available"},
        ],
    }


@router.post("/{action_id}/oasis")
def route_to_oasis(action_id: str, handoff: OasisHandoff | None = None):
    if os.getenv("OASIS_API_KEY"):
        expected = os.getenv("AR_SIEGE_OPERATOR_TOKEN", "")
        if not expected:
            raise HTTPException(status_code=503, detail="Oasis handoff requires an operator passcode on the server. The action remains paused; use the local human fallback.")
        supplied = handoff.operator_token if handoff else ""
        if not secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(status_code=403, detail="Enter the operator passcode to send this request to Oasis.")
    try:
        return send_review(action_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown action.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OasisUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/{action_id}", response_model=ActionRecord)
def review_action(action_id: str, review: Review):
    try:
        return resolve_action(action_id, approved=review.approved, reviewer=review.reviewer)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown action.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
