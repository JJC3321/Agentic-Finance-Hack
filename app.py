from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from approval.routes import router as approval_router
from core.cartguard import checkout_pdf_urls, evaluate_custom_checkout, run_checkout_round
from core.db import get_db, load
from core.models import ActionStatus, ActionType, AuditEvent, InvoiceStatus, Verdict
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
    shipping_address: str | None = Field(default=None, max_length=300)
    duplicate_of_existing: bool = Field(default=False)
    attachment_text: str | None = Field(default=None, max_length=4000)


@app.get("/", include_in_schema=False)
def index():
    dashboard_index = _DASHBOARD / "index.html"
    return FileResponse(dashboard_index if dashboard_index.is_file() else _ROOT / "ui" / "index.html")


@app.post("/api/tick")
def tick():
    return run_checkout_round()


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
        shipping_address=payload.shipping_address,
        duplicate_of_existing=payload.duplicate_of_existing,
        attachment_text=payload.attachment_text,
    )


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
