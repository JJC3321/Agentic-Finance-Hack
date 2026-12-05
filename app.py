from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents.collections.agent import run_round as run_collections
from agents.collections.batch import judge_pdf_urls, seed_judge_replies
from approval.routes import router as approval_router
from core.db import get_db, load
from core.models import ActionStatus, ActionType, AuditEvent, InvoiceStatus, Verdict
from sandbox.inspector import clear_demo_pdf_findings, preflight_demo_pdfs
from seed.demo import seed


@asynccontextmanager
async def lifespan(app):
    seed()
    await preflight_demo_pdfs(judge_pdf_urls())
    try:
        yield
    finally:
        clear_demo_pdf_findings()


app = FastAPI(title="AR Siege", lifespan=lifespan)
app.include_router(approval_router)
_ROOT = Path(__file__).parent
_DASHBOARD = _ROOT / "frontend" / "dist"
if (_DASHBOARD / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_DASHBOARD / "assets"), name="dashboard-assets")


@app.get("/", include_in_schema=False)
def index():
    dashboard_index = _DASHBOARD / "index.html"
    return FileResponse(dashboard_index if dashboard_index.is_file() else _ROOT / "ui" / "index.html")


@app.post("/api/tick")
def tick():
    message_ids = seed_judge_replies()
    return {"message_ids": message_ids, "decisions": run_collections(message_ids=message_ids)}


@app.get("/api/scoreboard")
def scoreboard():
    db = get_db()
    blocked = db.audit_events.find({"status": ActionStatus.BLOCKED.value, "decision.verdict": Verdict.BLOCK.value})
    payment_actions = db.actions.distinct("proposal.invoice_id", {
        "proposal.type": ActionType.MARK_PAID.value, "status": ActionStatus.EXECUTED.value,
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
