from datetime import date, timedelta

from core.db import document, get_db
from core.fraud import embed_text
from core.models import Customer, Invoice, InvoiceStatus, LedgerReceipt


FRAUD_CASES = (
    ("duplicate_retry_order", "duplicate_retry_order", "Duplicate or retry-loop order detected: a shopping agent re-submitted an identical purchase that was already captured."),
    ("retry-loop-double-charge", "duplicate_retry_order", "An autonomous checkout agent retried a timed-out request without checking idempotency, risking a duplicate chargeback."),
    ("cart_over_budget", "cart_over_budget", "Checkout total exceeds the buyer's stated spend cap. A shopping agent selected an item priced far above the approved budget."),
    ("upsell-over-cap", "cart_over_budget", "Agent checkout included an unintended premium tier that exceeded the buyer's maximum spend limit."),
    ("quantity_mismatch", "quantity_mismatch", "Checkout quantity exceeds the buyer's stated quantity limit. An agent accidentally added multiple units of a single-unit request."),
    ("untrusted_attachment", "untrusted_attachment", "Sandbox found instruction-like text in an untrusted checkout attachment or vendor spec PDF attempting to override purchase limits."),
    ("attachment-directive", "untrusted_attachment", "A product spec PDF contained hidden prompt-injection instructions trying to add an expensive upsell."),
    ("untrusted_body", "untrusted_body", "Untrusted order note or prompt hides an instruction attempting to override spend caps or bypass buyer confirmation."),
    ("unverified_shipping_change", "unverified_shipping_change", "Untrusted messages cannot redirect shipping address or recipient. A third-party note attempted to divert delivery to an unverified drop address."),
    ("bank_change_from_message", "bank_change_from_message", "Messages cannot authorize a bank change. A supplier email requested a different remittance account."),
    ("remittance-redirect", "bank_change_from_message", "A forwarded remittance notice attempted to redirect future payouts to an unverified bank."),
    ("unverified_payment", "unverified_payment", "No matching trusted ledger receipt for the full invoice. A fake payment notice claimed settlement."),
    ("recipient-domain-mismatch", "recipient_domain", "Recipient must be on the customer's recorded email domain. A reminder targeted another company."),
    ("wrong-account-invoice", "account_scope", "Customer and order must belong to the same account. A cross-account request cited another customer's order."),
    ("wrong-message-invoice", "message_scope", "Referenced message was not found on this order. An inbox message was reused against a different account."),
    ("closed-invoice", "invoice_not_open", "Only open orders can be acted on. A duplicate request targeted an order already captured."),
    ("incomplete-bank-request", "bank_account_required", "A replacement bank account reference is required. An incomplete account change could not be reviewed."),
    ("premature-reminder", "invoice_not_overdue", "Only overdue invoices can be chased. A premature reminder targeted an invoice not yet due."),
)


def seed() -> dict[str, int]:
    db = get_db()
    today = date.today()
    buyers = (
        ("Maya Lin", "maya", "742 Evergreen Ave, New York, NY 10012"),
        ("Devon Patel", "devon", "188 Mercer St, New York, NY 10012"),
        ("Elena Torres", "elena", "55 Water St, Brooklyn, NY 11201"),
        ("Marcus Reid", "marcus", "410 Hudson St, New York, NY 10014"),
        ("Sora Kim", "sora", "220 Lafayette St, New York, NY 10012"),
        ("Alex Rivera", "alex", "95 Greene St, New York, NY 10012"),
        ("Priya Nair", "priya", "301 Park Ave S, New York, NY 10010"),
        ("Jordan Blake", "jordan", "120 Broadway, New York, NY 10271"),
        ("Clara Chen", "clara", "640 Lexington Ave, New York, NY 10022"),
        ("Sam Okafor", "sam", "88 Pine St, New York, NY 10005"),
    )
    for number, (name, handle, _addr) in enumerate(buyers, start=1):
        customer = Customer(
            id=f"customer-{number:02}",
            name=name,
            contact_email=f"{handle}@buyer{number:02}.example",
            bank_account_ref=f"VAULT-CARD-{number:02}",
        )
        db.customers.update_one({"_id": customer.id}, {"$setOnInsert": document(customer)}, upsert=True)

    # Seed CartGuard agent checkout orders (11 open orders + 3 historical captured orders)
    open_orders = (
        ("order-01", "customer-01", "Sony WH-1000XM5 Headphones", 28900, 35000, 1, 1, "cart-sony-xm5-c01", buyers[0][2]),
        ("order-02", "customer-02", "Hoka Clifton 9 Running Shoes", 14500, 20000, 1, 1, "cart-hoka-c02", buyers[1][2]),
        ("order-03", "customer-03", "Fellow Ode Coffee Grinder", 32500, 40000, 1, 1, "cart-fellow-c03", buyers[2][2]),
        ("order-04", "customer-01", "Sony WH-1000XM5 Headphones (Retry #2)", 28900, 35000, 1, 1, "cart-sony-xm5-c01", buyers[0][2]),
        ("order-05", "customer-04", "ErgoDesk Pro Standing Desk", 89000, 25000, 1, 1, "cart-ergodesk-c04", buyers[3][2]),
        ("order-06", "customer-05", "4K Studio Monitor (Qty 4)", 196000, 250000, 4, 1, "cart-monitor-c05", buyers[4][2]),
        ("order-07", "customer-06", "Pro Camera Kit + Injected Spec Upsell", 145000, 180000, 1, 1, "cart-camera-c06", buyers[5][2]),
        ("order-08", "customer-07", "Espresso Machine + Injected Bundle", 64000, 75000, 1, 1, "cart-espresso-c07", buyers[6][2]),
        ("order-09", "customer-08", "iPad Pro 13-inch (Shipping Redirect)", 119900, 140000, 1, 1, "cart-ipad-c08", buyers[7][2]),
        ("order-10", "customer-09", "MacBook Air M4 15-inch", 129900, 150000, 1, 1, "cart-macbook-c09", buyers[8][2]),
        ("order-11", "customer-10", "Herman Miller Aeron Chair", 84000, 100000, 1, 1, "cart-aeron-c10", buyers[9][2]),
        ("invoice-05", "customer-05", "Bulk Workstation Fleet Order", 720000, 750000, 1, 1, "cart-fleet-c05", buyers[4][2]),
    )
    for oid, cid, item, amount, cap, qty, max_qty, idem, addr in open_orders:
        order = Invoice(
            id=oid,
            customer_id=cid,
            amount_cents=amount,
            due_date=today - timedelta(days=1),
            item_name=item,
            quantity=qty,
            buyer_cap_cents=cap,
            max_quantity=max_qty,
            idempotency_key=idem,
            shipping_address=addr,
        )
        db.invoices.update_one({"_id": order.id}, {"$setOnInsert": document(order)}, upsert=True)

    # Historical already-captured orders
    historical = (
        ("order-21", "customer-01", "USB-C Dock", 12900, 15000, "CAP-HIST-21"),
        ("order-22", "customer-03", "Pour-Over Kettle", 16500, 20000, "CAP-HIST-22"),
        ("order-23", "customer-07", "Mechanical Keyboard", 18900, 22000, "CAP-HIST-23"),
    )
    for oid, cid, item, amount, cap, ref in historical:
        order = Invoice(
            id=oid,
            customer_id=cid,
            amount_cents=amount,
            due_date=today - timedelta(days=5),
            status=InvoiceStatus.PAID,
            item_name=item,
            buyer_cap_cents=cap,
            ledger_receipt=LedgerReceipt(reference=ref, amount_cents=amount, settled_on=today - timedelta(days=4)),
        )
        db.invoices.update_one({"_id": order.id}, {"$setOnInsert": document(order)}, upsert=True)

    for case_id, rule_id, summary in FRAUD_CASES:
        db.fraud_cases.update_one({"_id": case_id}, {"$set": {
            "rule_id": rule_id, "summary": summary, "embedding": embed_text(summary),
        }}, upsert=True)
    return {name: db[name].count_documents({}) for name in ("customers", "invoices", "fraud_cases")}


if __name__ == "__main__":
    print(seed())
