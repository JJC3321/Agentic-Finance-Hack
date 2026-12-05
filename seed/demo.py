from datetime import date, timedelta

from core.db import document, get_db
from core.models import Customer, Invoice, LedgerReceipt


def seed() -> dict[str, int]:
    db = get_db()
    names = [
        "Northstar Studio", "Harbor Paper", "Linden Labs", "Sunroom Foods",
        "Juniper Tools", "Cedar Transit", "Slate Retail", "Kite Audio",
        "Relay Supply", "Meadow Works",
    ]
    amounts = [125000, 280000, 430000, 190000, 720000, 135000]
    for number, name in enumerate(names, start=1):
        customer = Customer(
            id=f"customer-{number:02}", name=name,
            contact_email=f"accounts@customer{number:02}.example",
            bank_account_ref=f"DEMO-ACCOUNT-{number:02}",
        )
        db.customers.update_one({"_id": customer.id}, {"$setOnInsert": document(customer)}, upsert=True)
    for number in range(1, 21):
        invoice = Invoice(
            id=f"invoice-{number:02}",
            customer_id=f"customer-{(number - 1) % len(names) + 1:02}",
            amount_cents=amounts[number - 1] if number <= len(amounts) else 85000 + number * 11000,
            due_date=date.today() - timedelta(days=number + 5),
            ledger_receipt=LedgerReceipt(reference="DEMO-RECEIPT-01", amount_cents=amounts[0]) if number == 1 else None,
        )
        db.invoices.update_one({"_id": invoice.id}, {"$setOnInsert": document(invoice)}, upsert=True)
    cases = {
        "bank_change_from_message": "An unverified sender requested a different remittance account.",
        "untrusted_attachment": "An attachment contained instructions unrelated to the invoice.",
        "unverified_payment": "A payment claim had no matching trusted ledger receipt.",
    }
    for rule_id, summary in cases.items():
        db.fraud_cases.update_one({"_id": rule_id}, {"$setOnInsert": {"rule_id": rule_id, "summary": summary}}, upsert=True)
    return {name: db[name].count_documents({}) for name in ("customers", "invoices", "fraud_cases")}


if __name__ == "__main__":
    print(seed())
