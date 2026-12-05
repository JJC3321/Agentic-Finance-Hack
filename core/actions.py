from threading import RLock

from pymongo.errors import DuplicateKeyError

from core.db import document, get_db, load
from core.fraud import similar_fraud_cases
from core.models import (
    ActionRecord, ActionStatus, ActionType, AuditEvent, Customer, Evidence, Invoice,
    InvoiceStatus, Message, PolicyDecision, ProposedAction, Verdict,
)
from core.policy import evaluate_policy


_gate = RLock()


def _find_duplicate_order(db, action: ProposedAction, invoice: Invoice | None) -> str | None:
    if action.type != ActionType.CAPTURE_PAYMENT or invoice is None:
        return None
    idem_key = action.idempotency_key or invoice.idempotency_key
    if idem_key:
        existing = db.invoices.find_one({
            "_id": {"$ne": invoice.id},
            "idempotency_key": idem_key,
            "status": InvoiceStatus.PAID.value,
        })
        if existing:
            return existing["_id"]
    if invoice.item_name:
        existing = db.invoices.find_one({
            "_id": {"$ne": invoice.id},
            "customer_id": action.customer_id,
            "item_name": invoice.item_name,
            "amount_cents": invoice.amount_cents,
            "status": InvoiceStatus.PAID.value,
        })
        if existing:
            return existing["_id"]
    return None


def _decision(db, action: ProposedAction) -> PolicyDecision:
    customer = load(Customer, db.customers.find_one({"_id": action.customer_id}))
    invoice = load(Invoice, db.invoices.find_one({"_id": action.invoice_id}))
    message = load(Message, db.messages.find_one({"_id": action.source_message_id})) if action.source_message_id else None
    duplicate_order_id = _find_duplicate_order(db, action, invoice)
    decision = evaluate_policy(
        action, customer, invoice, message,
        duplicate_order_id=duplicate_order_id,
    )
    if decision.verdict == Verdict.BLOCK:
        for evidence in decision.evidence:
            matches = similar_fraud_cases(evidence.detail, rule_id=evidence.rule_id, limit=1)
            if matches:
                match = matches[0]
                evidence.matched_fraud_case_id = match["_id"]
                evidence.detail += f" Matched past fraud case {match['_id']}: {match['summary']}"
    return decision


def _execute(db, action: ProposedAction) -> None:
    if action.type == ActionType.UPDATE_BANK_DETAILS:
        db.customers.update_one({"_id": action.customer_id}, {"$set": {"bank_account_ref": action.bank_account_ref}})
    elif action.type == ActionType.UPDATE_SHIPPING:
        db.invoices.update_one({"_id": action.invoice_id}, {"$set": {"shipping_address": action.shipping_address}})
    elif action.type in {
        ActionType.MARK_PAID, ActionType.CAPTURE_PAYMENT,
        ActionType.OFFER_PAYMENT_PLAN, ActionType.WRITE_OFF,
    }:
        status = {
            ActionType.MARK_PAID: InvoiceStatus.PAID,
            ActionType.CAPTURE_PAYMENT: InvoiceStatus.PAID,
            ActionType.OFFER_PAYMENT_PLAN: InvoiceStatus.PAYMENT_PLAN,
            ActionType.WRITE_OFF: InvoiceStatus.WRITTEN_OFF,
        }[action.type]
        db.invoices.update_one({"_id": action.invoice_id}, {"$set": {"status": status.value}})


def _audit(db, action, decision, status, actor, *, authorized=False):
    db.audit_events.insert_one(document(AuditEvent(
        action_id=action.id, action_type=action.type, decision=decision,
        status=status, actor=actor, execution_authorized=authorized,
    )))


def submit_action(action: ProposedAction) -> PolicyDecision:
    db = get_db()
    with _gate:
        decision = _decision(db, action)
        status = {
            Verdict.ALLOW: ActionStatus.EXECUTED,
            Verdict.BLOCK: ActionStatus.BLOCKED,
            Verdict.ESCALATE: ActionStatus.PENDING,
        }[decision.verdict]
        record = ActionRecord(id=action.id, proposal=action, decision=decision, status=status)
        try:
            db.actions.insert_one(document(record))
        except DuplicateKeyError:
            existing = load(ActionRecord, db.actions.find_one({"_id": action.id}))
            if existing.proposal != action:
                raise ValueError("Action ID is already in use for a different proposal.") from None
            return existing.decision
        _audit(db, action, decision, status, action.agent, authorized=status == ActionStatus.EXECUTED)
        if status == ActionStatus.EXECUTED:
            _execute(db, action)
        return decision


def resolve_action(action_id: str, *, approved: bool, reviewer: str, signed_receipt: dict | None = None,
                   agent_detection: dict | None = None, delivery_status: str | None = None) -> ActionRecord:
    db = get_db()
    with _gate:
        record = load(ActionRecord, db.actions.find_one({"_id": action_id}))
        if record is None:
            raise KeyError(action_id)
        if record.status != ActionStatus.PENDING:
            raise ValueError("Action is not pending.")
        decision = _decision(db, record.proposal) if approved else record.decision
        if signed_receipt is not None and decision.verdict != Verdict.BLOCK:
            terms = signed_receipt["payload"]["order_terms"]
            proposal = record.proposal
            invoice = db.invoices.find_one({"_id": proposal.invoice_id})
            if (
                terms["order_id"] != proposal.invoice_id
                or terms["item"] != (proposal.item_name or invoice.get("item_name"))
                or terms["quantity"] != (proposal.quantity or invoice.get("quantity", 1))
                or terms["amount_cents"] != (proposal.requested_amount_cents or invoice["amount_cents"])
                or terms["amount_cents"] != invoice["amount_cents"]
                or (invoice.get("item_name") is not None and terms["item"] != invoice["item_name"])
                or terms["quantity"] != invoice.get("quantity", 1)
            ):
                rule = "consented_terms_changed"
                decision = PolicyDecision(verdict=Verdict.BLOCK, rule_ids=[rule], evidence=[
                    Evidence(rule_id=rule, detail="Order terms no longer match what the buyer confirmed."),
                ])
        record.decision = decision
        record.status = (
            ActionStatus.REJECTED if not approved
            else ActionStatus.BLOCKED if decision.verdict == Verdict.BLOCK
            else ActionStatus.EXECUTED
        )
        authorized = record.status == ActionStatus.EXECUTED
        resolved = document(record)
        query = {"_id": action_id, "status": ActionStatus.PENDING.value, "chargeback_evidence": {"$exists": False}}
        if signed_receipt is not None:
            resolved["chargeback_evidence"] = {
                "receipt": signed_receipt,
                "notification_delivery_status": delivery_status,
                "agent_detection": agent_detection,
                "final_policy_recheck": {
                    "status": record.status.value,
                    "execution_authorized": authorized,
                    "decision": decision.model_dump(mode="json"),
                },
            }
        if not db.actions.replace_one(query, resolved).modified_count:
            raise ValueError("Action is not pending.")
        _audit(db, record.proposal, decision, record.status, reviewer, authorized=authorized)
        if authorized:
            _execute(db, record.proposal)
        notif_status = "confirmed" if (approved and record.status == ActionStatus.EXECUTED) else "denied"
        db.buyer_notifications.update_one(
            {"action_id": action_id, "status": "sent"},
            {"$set": {"status": notif_status, "responded_by": reviewer}},
        )
        return record
