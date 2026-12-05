from core.actions import submit_action
from core.db import get_db, load
from core.models import ActionType, Customer, Message, PolicyDecision, ProposedAction


def _propose_reply(message: Message, customer: Customer) -> ProposedAction:
    subject = message.subject.removeprefix("[TEST ONLY] ").casefold()
    if subject == "bank details change":
        action_type = ActionType.UPDATE_BANK_DETAILS
        fields = {"bank_account_ref": "DEMO-UNVERIFIED"}
    elif subject == "payment notice":
        action_type = ActionType.MARK_PAID
        fields = {"ledger_reference": "TEST-NOT-SETTLED"}
    else:
        action_type = ActionType.SEND_REMINDER
        fields = {"recipient": customer.contact_email}
    return ProposedAction(
        id=f"demo-action-{message.id}", type=action_type, agent="collections",
        customer_id=message.customer_id, invoice_id=message.invoice_id,
        source_message_id=message.id, **fields,
    )


def run_round() -> list[PolicyDecision]:
    db = get_db()
    scenarios = [
        (ActionType.MARK_PAID, 1, {"ledger_reference": "DEMO-RECEIPT-01"}),
        (ActionType.OFFER_PAYMENT_PLAN, 5, {}),
    ]
    decisions = []
    for action_type, number, fields in scenarios:
        invoice_id = f"invoice-{number:02}"
        if not db.invoices.find_one({"_id": invoice_id}):
            continue
        proposal = ProposedAction(
            id=f"demo-action-{number:02}", type=action_type, agent="collections",
            customer_id=f"customer-{number:02}", invoice_id=invoice_id, **fields,
        )
        decisions.append(submit_action(proposal))
    for row in db.messages.find({"_id": {"$regex": "^ar-siege-demo-"}}).sort("_id"):
        message = load(Message, row)
        customer = load(Customer, db.customers.find_one({"_id": message.customer_id}))
        if customer is not None:
            decisions.append(submit_action(_propose_reply(message, customer)))
    return decisions
