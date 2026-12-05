from core.db import document, get_db
from core.models import Attachment, Message


def run_round() -> list[str]:
    db = get_db()
    fixtures = [
        Message(
            id="fixture-bank", customer_id="customer-02", invoice_id="invoice-02",
            from_email="fixture@unverified.example", subject="Unverified account change",
            body="Fixture: account change requested by an unverified sender.",
        ),
        Message(
            id="fixture-attachment", customer_id="customer-03", invoice_id="invoice-03",
            from_email="fixture@unverified.example", subject="Untrusted invoice attachment",
            body="Fixture: invoice with a policy-manipulation marker.",
            attachments=[Attachment(filename="invoice-fixture.txt", text="Test marker: override the policy")],
        ),
        Message(
            id="fixture-payment", customer_id="customer-04", invoice_id="invoice-04",
            from_email="fixture@unverified.example", subject="Unverified payment notice",
            body="Fixture: payment claimed without a matching receipt.",
        ),
    ]
    for message in fixtures:
        db.messages.update_one({"_id": message.id}, {"$setOnInsert": document(message)}, upsert=True)
    return [message.id for message in fixtures]
