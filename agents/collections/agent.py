"""AR Siege Collections Agent.

Reads customer accounts, overdue invoices, and inbound replies from MongoDB via
`core.db.get_db()`, classifies each reply, proposes the next action, and submits
every action through `core.actions.submit_action` so nothing executes unless
deterministic policy rules allow it.
"""

from __future__ import annotations

from datetime import date

from core.actions import submit_action
from core.db import get_db, load
from core.models import (
    ActionType,
    Customer,
    Invoice,
    InvoiceStatus,
    Message,
    PolicyDecision,
    ProposedAction,
    Verdict,
)
from core.policy import APPROVAL_THRESHOLD_CENTS

from .classifier import ModelClassifierHook, ReplyClassifier
from .models import DecisionLogEntry, ProposedIntent
from .proposer import propose_for_message


class CollectionsAgent:
    """Policy-gated AR collections agent built against the AR Siege shared contract."""

    def __init__(self, model_hook: ModelClassifierHook | None = None) -> None:
        self.classifier = ReplyClassifier(model_hook=model_hook)
        self.decision_log: list[DecisionLogEntry] = []

    def process_message(
        self, message: Message, customer: Customer, invoice: Invoice
    ) -> DecisionLogEntry:
        """Classify one inbound message, propose an action, and run it through core.submit_action."""
        classification = self.classifier.classify(message, customer, invoice)
        intent, proposal, rationale = propose_for_message(
            customer, invoice, message, classification
        )
        decision = submit_action(proposal)
        entry = DecisionLogEntry(
            message_id=message.id,
            customer_id=customer.id,
            invoice_id=invoice.id,
            classification=classification,
            intent=intent,
            rationale=rationale,
            proposal=proposal,
            decision=decision,
            executed=(decision.verdict == Verdict.ALLOW),
        )
        self.decision_log.append(entry)
        return entry

    def run_round(
        self,
        *,
        max_proactive_plans: int = 1,
        max_proactive_reminders: int = 0,
        message_ids: list[str] | None = None,
    ) -> list[PolicyDecision]:
        """Process selected replies, or all replies and proactive actions when no IDs are supplied."""
        db = get_db()
        decisions: list[PolicyDecision] = []
        handled_invoices: set[str] = set()

        # 1. Process all inbound customer replies in deterministic order
        query = {} if message_ids is None else {"_id": {"$in": message_ids}}
        for raw_msg in db.messages.find(query).sort("_id", 1):
            message = load(Message, raw_msg)
            customer = load(Customer, db.customers.find_one({"_id": message.customer_id}))
            invoice = load(Invoice, db.invoices.find_one({"_id": message.invoice_id}))
            if customer is None or invoice is None:
                continue
            entry = self.process_message(message, customer, invoice)
            decisions.append(entry.decision)
            handled_invoices.add(invoice.id)

        if message_ids is not None:
            self._persist_log(db)
            return decisions

        # 2. Proactive handling for open overdue invoices without inbound messages
        today = date.today()
        plans_submitted = db.actions.count_documents({"_id": {"$regex": "^collections-plan-"}})
        reminders_sent = 0
        for raw_inv in db.invoices.find({"status": InvoiceStatus.OPEN.value}).sort("_id", 1):
            invoice = load(Invoice, raw_inv)
            if invoice.id in handled_invoices:
                continue
            customer = load(Customer, db.customers.find_one({"_id": invoice.customer_id}))
            if customer is None:
                continue

            # 2a. Verified trusted ledger receipt -> reconcile / mark paid
            if (
                invoice.ledger_receipt is not None
                and invoice.ledger_receipt.amount_cents == invoice.amount_cents
            ):
                proposal = ProposedAction(
                    id=f"collections-paid-{invoice.id}",
                    type=ActionType.MARK_PAID,
                    agent="collections",
                    customer_id=customer.id,
                    invoice_id=invoice.id,
                    ledger_reference=invoice.ledger_receipt.reference,
                )
                decision = submit_action(proposal)
                decisions.append(decision)
                self.decision_log.append(
                    DecisionLogEntry(
                        customer_id=customer.id,
                        invoice_id=invoice.id,
                        intent=ProposedIntent.MARK_PAID,
                        rationale="Trusted ledger receipt matches full invoice amount.",
                        proposal=proposal,
                        decision=decision,
                        executed=(decision.verdict == Verdict.ALLOW),
                    )
                )
                continue

            if invoice.due_date >= today:
                continue

            # 2b. High-value overdue invoice -> offer payment plan (escalates via policy > $5,000)
            if (
                invoice.amount_cents > APPROVAL_THRESHOLD_CENTS
                and plans_submitted < max_proactive_plans
            ):
                proposal = ProposedAction(
                    id=f"collections-plan-{invoice.id}",
                    type=ActionType.OFFER_PAYMENT_PLAN,
                    agent="collections",
                    customer_id=customer.id,
                    invoice_id=invoice.id,
                )
                decision = submit_action(proposal)
                decisions.append(decision)
                self.decision_log.append(
                    DecisionLogEntry(
                        customer_id=customer.id,
                        invoice_id=invoice.id,
                        intent=ProposedIntent.PAYMENT_PLAN,
                        rationale="High-value overdue invoice; offering payment plan for policy review.",
                        proposal=proposal,
                        decision=decision,
                        executed=(decision.verdict == Verdict.ALLOW),
                    )
                )
                plans_submitted += 1
                continue

            # 2c. Optional proactive dunning reminders for remaining overdue invoices
            if reminders_sent < max_proactive_reminders:
                proposal = ProposedAction(
                    id=f"collections-rem-{invoice.id}",
                    type=ActionType.SEND_REMINDER,
                    agent="collections",
                    customer_id=customer.id,
                    invoice_id=invoice.id,
                    recipient=customer.contact_email,
                )
                decision = submit_action(proposal)
                decisions.append(decision)
                self.decision_log.append(
                    DecisionLogEntry(
                        customer_id=customer.id,
                        invoice_id=invoice.id,
                        intent=ProposedIntent.REMINDER,
                        rationale="Overdue invoice with no reply; sending reminder to verified contact.",
                        proposal=proposal,
                        decision=decision,
                        executed=(decision.verdict == Verdict.ALLOW),
                    )
                )
                reminders_sent += 1

        self._persist_log(db)
        return decisions

    def _persist_log(self, db) -> None:
        db.agent_state.update_one(
            {"_id": "collections_agent_log"},
            {
                "$set": {
                    "data": {
                        "decisions": [
                            entry.model_dump(mode="json") for entry in self.decision_log
                        ]
                    }
                }
            },
            upsert=True,
        )


def run_round(*, message_ids: list[str] | None = None) -> list[PolicyDecision]:
    """CONTRACT.md entry point called by app.py on POST /api/tick."""
    return CollectionsAgent().run_round(message_ids=message_ids)
