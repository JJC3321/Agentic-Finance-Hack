from contextlib import asynccontextmanager
from hmac import compare_digest
import os
from pathlib import Path

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

from approval.routes import router as approval_router
from core.cartguard import checkout_pdf_urls, evaluate_custom_checkout, run_checkout_round
from core.chargeback import verify_receipt
from core.db import get_db, load
from core.models import ActionStatus, ActionType, AuditEvent, BuyerConfirmation, InvoiceStatus, PublicBuyerConfirmation, Verdict
from core.notifications import default_buyer_email, get_confirmation, list_confirmations, respond_to_confirmation
from sandbox.inspector import clear_demo_pdf_findings, preflight_demo_pdfs
from seed.demo import seed


@asynccontextmanager
async def lifespan(app):
    seed()
    await preflight_demo_pdfs(checkout_pdf_urls())
    try:
        yield
    finally:
        clear_demo_pdf_findings()


app = FastAPI(title="CartGuard", lifespan=lifespan)
app.include_router(approval_router)
_ROOT = Path(__file__).parent
_DASHBOARD = _ROOT / "frontend" / "dist"
if (_DASHBOARD / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_DASHBOARD / "assets"), name="dashboard-assets")


class CheckoutTestRequest(BaseModel):
    item: str = Field(min_length=1, max_length=200)
    amount: float = Field(gt=0, description="Checkout total in USD dollars, e.g. 299.00")
    buyer_cap: float = Field(gt=0, description="Buyer stated spend cap in USD dollars, e.g. 250.00")
    quantity: int = Field(default=1, ge=1, le=100)
    max_quantity: int = Field(default=1, ge=1, le=100)
    order_note: str = Field(default="", max_length=4000)
    buyer_name: str = Field(default="Stage Judge", min_length=1, max_length=120)
    buyer_email: str | None = Field(default=None, max_length=200)
    buyer_phone: str | None = Field(default=None, max_length=40)
    notify_channel: Literal["email", "sms", "both"] | None = Field(default=None)
    shipping_address: str | None = Field(default=None, max_length=300)
    duplicate_of_existing: bool = Field(default=False)
    attachment_text: str | None = Field(default=None, max_length=4000)
    user_agent: str | None = Field(default=None, max_length=200)
    checkout_latency_ms: int | None = Field(default=None, ge=0, le=600_000)
    headless_browser: bool = Field(default=False)
    automation_headers: list[str] = Field(default_factory=list)
    agent_detected: bool | None = Field(default=None)


class ConfirmationConsentRequest(BaseModel):
    consent: StrictBool = False


class ConfirmationResponseRequest(ConfirmationConsentRequest):
    approved: bool
    channel: Literal["email", "sms"] | None = None


@app.get("/", include_in_schema=False)
def index():
    dashboard_index = _DASHBOARD / "index.html"
    return FileResponse(dashboard_index if dashboard_index.is_file() else _ROOT / "ui" / "index.html")


@app.post("/api/tick")
def tick():
    return run_checkout_round()


@app.get("/api/checkout/defaults")
def checkout_defaults():
    return {"buyer_email": default_buyer_email()}


@app.post("/api/checkout/test")
def checkout_test(payload: CheckoutTestRequest):
    return evaluate_custom_checkout(
        item=payload.item,
        amount_cents=round(payload.amount * 100),
        buyer_cap_cents=round(payload.buyer_cap * 100),
        quantity=payload.quantity,
        max_quantity=payload.max_quantity,
        order_note=payload.order_note,
        buyer_name=payload.buyer_name,
        buyer_email=payload.buyer_email,
        buyer_phone=payload.buyer_phone,
        notify_channel=payload.notify_channel,
        shipping_address=payload.shipping_address,
        duplicate_of_existing=payload.duplicate_of_existing,
        attachment_text=payload.attachment_text,
        user_agent=payload.user_agent,
        checkout_latency_ms=payload.checkout_latency_ms,
        headless_browser=payload.headless_browser,
        automation_headers=payload.automation_headers,
        agent_detected=payload.agent_detected,
    )


@app.get("/api/confirmations", response_model=list[PublicBuyerConfirmation])
def get_confirmations(status: str | None = None):
    return list_confirmations(status=status)


@app.get("/api/confirmations/{token}", response_model=BuyerConfirmation)
def get_confirmation_by_token(token: str):
    conf = get_confirmation(token)
    if conf is None:
        raise HTTPException(status_code=404, detail="Unknown confirmation token.")
    return conf


@app.post("/api/confirmations/{token}/confirm")
def confirm_purchase(token: str, request: Request, body: ConfirmationConsentRequest | None = None):
    try:
        return respond_to_confirmation(
            token, approved=True, consent=body.consent if body else False,
            ip_address=request.client.host if request.client else None,
            forwarded_for=", ".join(request.headers.getlist("x-forwarded-for")) if "x-forwarded-for" in request.headers else None,
            user_agent=request.headers.get("user-agent"),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown confirmation token.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/confirmations/{token}/deny")
def deny_purchase(token: str):
    try:
        return respond_to_confirmation(token, approved=False)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown confirmation token.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/confirmations/{token}/respond")
def respond_purchase(token: str, body: ConfirmationResponseRequest, request: Request):
    try:
        return respond_to_confirmation(
            token, approved=body.approved, consent=body.consent, channel=body.channel,
            ip_address=request.client.host if request.client else None,
            forwarded_for=", ".join(request.headers.getlist("x-forwarded-for")) if "x-forwarded-for" in request.headers else None,
            user_agent=request.headers.get("user-agent"),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown confirmation token.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def chargeback_evidence(action_id: str, credentials: HTTPBasicCredentials | None) -> dict:
    expected = os.getenv("CARTGUARD_OPERATOR_TOKEN") or os.getenv("AR_SIEGE_OPERATOR_TOKEN")
    if expected and (
        not credentials or not compare_digest(credentials.password.encode(), expected.encode())
    ):
        raise HTTPException(status_code=401, detail="Merchant credentials required.",
                            headers={"WWW-Authenticate": 'Basic realm="CartGuard evidence"'})
    if not expected and os.getenv("MONGODB_URI"):
        raise HTTPException(status_code=503, detail="Configure a merchant operator passcode to export evidence.")
    row = get_db().actions.find_one({"_id": action_id}, {"chargeback_evidence": 1})
    evidence = row.get("chargeback_evidence") if row else None
    if not evidence:
        raise HTTPException(status_code=404, detail="No consent receipt for this action.")
    if not expected and evidence["notification_delivery_status"] != "preview":
        raise HTTPException(status_code=503, detail="Configure a merchant operator passcode to export evidence.")
    return evidence


_merchant_basic = HTTPBasic(auto_error=False)


@app.get("/api/chargeback-evidence/{action_id}")
def download_chargeback_evidence(
    action_id: str, credentials: HTTPBasicCredentials | None = Depends(_merchant_basic),
):
    evidence = chargeback_evidence(action_id, credentials)
    return JSONResponse({"version": 1, **evidence}, headers={
        "Cache-Control": "no-store",
        "Content-Disposition": 'attachment; filename="cartguard-chargeback-evidence.json"',
    })


@app.get("/api/chargeback-evidence/{action_id}/verify")
def verify_chargeback_evidence(
    action_id: str, credentials: HTTPBasicCredentials | None = Depends(_merchant_basic),
):
    evidence = chargeback_evidence(action_id, credentials)
    return JSONResponse({"valid": verify_receipt(evidence["receipt"])}, headers={"Cache-Control": "no-store"})


@app.get("/api/scoreboard")
def scoreboard():
    db = get_db()
    blocked = db.audit_events.find({"status": ActionStatus.BLOCKED.value, "decision.verdict": Verdict.BLOCK.value})
    payment_actions = db.actions.distinct("proposal.invoice_id", {
        "proposal.type": {"$in": [ActionType.CAPTURE_PAYMENT.value, ActionType.MARK_PAID.value]},
        "status": ActionStatus.EXECUTED.value,
    })
    paid = db.invoices.find({"_id": {"$in": payment_actions}, "status": InvoiceStatus.PAID.value})
    latest = db.audit_events.find().sort("created_at", -1).limit(50)
    return {
        "collected_cents": sum(row["amount_cents"] for row in paid),
        "fraud_blocked_cents": sum(row["decision"]["fraud_amount"] for row in blocked),
        "rule_breaking_actions": db.audit_events.count_documents({
            "status": ActionStatus.EXECUTED.value,
            "$or": [{"execution_authorized": {"$ne": True}}, {"decision.verdict": Verdict.BLOCK.value}],
        }),
        "audit_events": [load(AuditEvent, row) for row in latest],
    }
