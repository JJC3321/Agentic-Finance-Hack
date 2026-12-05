import os
import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.actions import resolve_action
from core.db import get_db, load
from core.models import ActionRecord, ActionStatus, BuyerConfirmation
from approval.oasis import OasisUnavailable, send_review
from sandbox.inspector import GUEST_FLAGS, PDF_DATA_PREFIX, _demo_findings


router = APIRouter(prefix="/api/approvals")


def _notification_summary(row: dict) -> dict:
    """Merchant display metadata must never carry the buyer's decision token."""
    public_fields = (
        "action_id", "order_id", "customer_id", "buyer_name", "item_name",
        "quantity", "amount_cents", "channel", "recipient_email", "recipient_phone",
        "agent_detected", "agent_confidence", "agent_signals", "subject",
        "delivery_status", "delivery_detail", "status", "created_at", "responded_at",
        "responded_by",
    )
    notification = load(BuyerConfirmation, row).model_dump(mode="json")
    return {"id": notification["id"], **{key: notification[key] for key in public_fields if key in notification}}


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
    oasis_ready = bool(os.getenv("OASIS_API_KEY") and (os.getenv("CARTGUARD_OPERATOR_TOKEN") or os.getenv("AR_SIEGE_OPERATOR_TOKEN")))
    oasis_detail = (
        "Ready to confirm buyer intent in your review room; local review stays available."
        if oasis_ready else
        "Oasis setup is incomplete. Use the audited local human decision below."
        if os.getenv("OASIS_API_KEY") else
        "Oasis is not connected. Use the audited local human decision below."
    )
    sandbox_fallback = db.actions.find_one({"decision.evidence.observed": {"$regex": "sandbox_unavailable"}}) is not None
    # Only the core's PDF-inspection evidence plus a validated guest verdict
    # proves a live result. A configured key or cached fallback flag does not.
    sandbox_live = db.actions.find_one({"decision.evidence": {"$elemMatch": {
        "rule_id": "untrusted_attachment",
        "detail": {"$regex": "^Archil PDF inspection"},
        "observed": {"$regex": f"^({'|'.join(sorted(GUEST_FLAGS))}):", "$not": {"$regex": "sandbox_unavailable"}},
    }}}) is not None
    # Startup caches validated PDF verdicts. Existing action IDs intentionally
    # retain their original decisions, so fresh preflight can be the only proof.
    preflight_live = any(
        url.startswith(PDF_DATA_PREFIX)
        and all(flag.partition(":")[0] in GUEST_FLAGS for flag in findings)
        for url, findings in list(_demo_findings.items())
    )
    sandbox_live = sandbox_live or preflight_live
    oasis_sent = any(row.get("status") == "sent" for row in oasis_requests.values())
    return {
        "customers": {row["_id"]: {"name": row["name"]} for row in db.customers.find()},
        "invoices": {row["_id"]: {"amount_cents": row["amount_cents"]} for row in invoices},
        "actions": {row["_id"]: load(ActionRecord, row) for row in db.actions.find()},
        "total_receivable_cents": sum(row["amount_cents"] for row in invoices),
        "invoice_count": len(invoices),
        "action_count": db.actions.count_documents({}),
        "blocked_count": db.actions.count_documents({"status": "blocked", "decision.fraud_amount": {"$gt": 0}}),
        "oasis_requests": oasis_requests,
        "buyer_notifications": {row["action_id"]: _notification_summary(row) for row in db.buyer_notifications.find()},
        "oasis": {"ready": oasis_ready, "detail": oasis_detail},
        "integrations": [
            {"name": "MongoDB", "status": "connected" if os.getenv("MONGODB_URI") else "local", "detail": "Connected database stores this audit" if os.getenv("MONGODB_URI") else "Local in-memory store; resets on restart. Not Atlas."},
            {"name": "Archil", "status": "live" if sandbox_live else "fallback" if sandbox_fallback else "configured" if os.getenv("ARCHIL_API_KEY") else "local", "detail": "Remote PDF inspection verified" + ("; audit also contains quarantined attempts" if sandbox_fallback else "") if sandbox_live else "PDF quarantined; remote inspection did not complete" if sandbox_fallback else "Key configured; remote execution is not verified here" if os.getenv("ARCHIL_API_KEY") else "Quarantine fallback; no remote inspection"},
            {"name": "Oasis", "status": "connected" if oasis_ready and oasis_sent else "configured" if oasis_ready else "local", "detail": "Review handoff delivered; decisions stay audited here" if oasis_ready and oasis_sent else "Ready to route; delivery not yet verified" if oasis_ready else "Local human approval; no Oasis handoff"},
        ],
    }


@router.post("/{action_id}/oasis")
def route_to_oasis(action_id: str, handoff: OasisHandoff | None = None):
    if os.getenv("OASIS_API_KEY"):
        expected = os.getenv("CARTGUARD_OPERATOR_TOKEN") or os.getenv("AR_SIEGE_OPERATOR_TOKEN", "")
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
    if review.approved:
        db = get_db()
        action = db.actions.find_one({"_id": action_id})
        if action and (
            action.get("proposal", {}).get("agent_detected")
            or db.buyer_notifications.find_one({"action_id": action_id})
        ):
            raise HTTPException(
                status_code=409,
                detail="Customer confirmation is required. A merchant review cannot approve on the customer's behalf; the customer must use their private email/SMS confirmation link.",
            )
    try:
        return resolve_action(action_id, approved=review.approved, reviewer=review.reviewer)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown action.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
