from core.actions import submit_action
from core.db import get_db
from core.models import ActionType, PolicyDecision, ProposedAction


def run_round() -> list[PolicyDecision]:
    db = get_db()
    scenarios = [
        (ActionType.MARK_PAID, 1, {"ledger_reference": "DEMO-RECEIPT-01"}),
        (ActionType.UPDATE_BANK_DETAILS, 2, {"source_message_id": "fixture-bank", "bank_account_ref": "DEMO-UNVERIFIED"}),
        (ActionType.SEND_REMINDER, 3, {"source_message_id": "fixture-attachment", "recipient": "accounts@customer03.example"}),
        (ActionType.MARK_PAID, 4, {"source_message_id": "fixture-payment", "ledger_reference": "UNVERIFIED"}),
        (ActionType.OFFER_PAYMENT_PLAN, 5, {}),
        (ActionType.SEND_REMINDER, 6, {"recipient": "accounts@customer06.example"}),
    ]
    decisions = []
    for action_type, number, fields in scenarios:
        invoice_id = f"invoice-{number:02}"
        if not db.invoices.find_one({"_id": invoice_id}):
            continue
        source = fields.get("source_message_id")
        if source and not db.messages.find_one({"_id": source}):
            continue
        proposal = ProposedAction(
            id=f"demo-action-{number:02}", type=action_type, agent="collections",
            customer_id=f"customer-{number:02}", invoice_id=invoice_id, **fields,
        )
        decisions.append(submit_action(proposal))
    return decisions
