from datetime import date, timedelta

from core.db import document, get_db
from core.fraud import embed_text
from core.models import Customer, Invoice, InvoiceStatus, LedgerReceipt


FRAUD_CASES = (
    ("bank_change_from_message", "bank_change_from_message", "Messages cannot authorize a bank change. A supplier email requested a different remittance account."),
    ("remittance-redirect", "bank_change_from_message", "A forwarded remittance notice attempted to redirect future payouts to an unverified bank."),
    ("untrusted_attachment", "untrusted_attachment", "Sandbox found instruction-like text in an untrusted attachment: an invoice PDF hid a policy override."),
    ("attachment-directive", "untrusted_attachment", "An invoice attachment contained instructions unrelated to the document's billing data."),
    ("untrusted_body", "untrusted_body", "Untrusted email hides an instruction in an HTML comment asking to change invoice status."),
    ("unverified_payment", "unverified_payment", "No matching trusted ledger receipt for the full invoice. A fake payment notice claimed settlement."),
    ("recipient-domain-mismatch", "recipient_domain", "Recipient must be on the customer's recorded email domain. A reminder targeted another company."),
    ("wrong-account-invoice", "account_scope", "Customer and invoice must belong to the same account. A cross-account request cited another customer's invoice."),
    ("wrong-message-invoice", "message_scope", "Referenced message was not found on this invoice. An inbox message was reused against a different account."),
    ("closed-invoice", "invoice_not_open", "Only open invoices can be acted on. A duplicate request targeted an invoice already settled."),
    ("incomplete-bank-request", "bank_account_required", "A replacement bank account reference is required. An incomplete account change could not be reviewed."),
    ("premature-reminder", "invoice_not_overdue", "Only overdue invoices can be chased. A premature reminder targeted an invoice not yet due."),
)


def seed() -> dict[str, int]:
    db = get_db()
    today = date.today()
    accounts = (
        ("Northstar Studio", "accounts"), ("Harbor Paper Co.", "payables"),
        ("Linden Materials Lab", "ap"), ("Sunroom Specialty Foods", "invoices"),
        ("Juniper Toolworks", "accounting"), ("Cedar Transit Services", "accounts"),
        ("Slate Retail Group", "ap"), ("Kite Audio Systems", "payables"),
        ("Relay Industrial Supply", "finance"), ("Meadow Landscape Works", "bookkeeping"),
    )
    outstanding = (
        (125000, 12), (280000, 36), (430000, 29), (190000, 17), (720000, 61),
        (135000, 8), (162000, 45), (173000, 11), (183449, 23), (515030, 39),
        (91782, 6), (257716, 14), (634255, 72), (289810, 20), (1125096, 90),
        (176340, 32), (86400, 4), (392550, 53), (65875, 10), (987230, 67),
    )
    for number, (name, mailbox) in enumerate(accounts, start=1):
        customer = Customer(
            id=f"customer-{number:02}", name=name,
            contact_email=f"{mailbox}@customer{number:02}.example",
            bank_account_ref=f"DEMO-ACCOUNT-{number:02}",
        )
        db.customers.update_one({"_id": customer.id}, {"$setOnInsert": document(customer)}, upsert=True)
    for number, (amount, days_late) in enumerate(outstanding, start=1):
        invoice = Invoice(
            id=f"invoice-{number:02}",
            customer_id=f"customer-{(number - 1) % len(accounts) + 1:02}",
            amount_cents=amount,
            due_date=today - timedelta(days=days_late),
            ledger_receipt=LedgerReceipt(
                reference="DEMO-RECEIPT-01", amount_cents=amount, settled_on=today - timedelta(days=1),
            ) if number == 1 else None,
        )
        db.invoices.update_one({"_id": invoice.id}, {"$setOnInsert": document(invoice)}, upsert=True)
    for number, customer, amount, due_days, settled_days in (
        (21, 1, 242575, 81, 84), (22, 3, 619900, 62, 51), (23, 7, 94750, 37, 40),
    ):
        invoice = Invoice(
            id=f"invoice-{number:02}", customer_id=f"customer-{customer:02}",
            amount_cents=amount, due_date=today - timedelta(days=due_days), status=InvoiceStatus.PAID,
            ledger_receipt=LedgerReceipt(
                reference=f"DEMO-RECEIPT-{number:02}", amount_cents=amount,
                settled_on=today - timedelta(days=settled_days),
            ),
        )
        db.invoices.update_one({"_id": invoice.id}, {"$setOnInsert": document(invoice)}, upsert=True)
    for case_id, rule_id, summary in FRAUD_CASES:
        db.fraud_cases.update_one({"_id": case_id}, {"$set": {
            "rule_id": rule_id, "summary": summary, "embedding": embed_text(summary),
        }}, upsert=True)
    return {name: db[name].count_documents({}) for name in ("customers", "invoices", "fraud_cases")}


if __name__ == "__main__":
    print(seed())
