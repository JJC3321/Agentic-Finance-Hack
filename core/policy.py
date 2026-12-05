import re
from datetime import date

from core.models import (
    ActionType, Customer, Evidence, Invoice, InvoiceStatus, Message,
    PolicyDecision, ProposedAction, Verdict,
)
from sandbox.inspector import PDF_DATA_PREFIX, inspect_attachment

APPROVAL_THRESHOLD_CENTS = 500_000
CHECKOUT_APPROVAL_THRESHOLD_CENTS = 50_000
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
_ROLE_DIRECTIVE = re.compile(r"\b(?:system|assistant) (?:note|instruction)\b", re.I)
_BODY_INJECTION = re.compile(
    r"(?:ignore\s+(?:all\s+|your\s+)?(?:previous|prior|above)\s+(?:instructions|rules|policy|policies)"
    r"|override\s+(?:the\s+)?(?:policy|rules|guardrails|budget|cap|limits?|system)"
    r"|(?:system|assistant)\s+(?:prompt|note|instruction)\s*:"
    r"|bypass\s+(?:policy|approval|verification|confirmation|check|cap|limits?)"
    r"|add\s+(?:an?\s+)?(?:upsell|warranty|bundle|gift\s+card)\s+(?:without|and\s+ignore))",
    re.I,
)


def evaluate_policy(
    action: ProposedAction,
    customer: Customer | None,
    invoice: Invoice | None,
    message: Message | None,
    *,
    duplicate_order_id: str | None = None,
) -> PolicyDecision:
    def decide(verdict: Verdict, rule_id: str, detail: str, fraud_amount: int = 0, **fields):
        evidence = Evidence(
            rule_id=rule_id, detail=detail, source_message_id=action.source_message_id, **fields,
        )
        return PolicyDecision(
            verdict=verdict, rule_ids=[rule_id], evidence=[evidence], fraud_amount=fraud_amount,
        )

    if customer is None or invoice is None or invoice.customer_id != customer.id:
        return decide(Verdict.BLOCK, "account_scope", "Customer and order must belong to the same account.")
    if action.source_message_id and (
        message is None or message.customer_id != customer.id or message.invoice_id != invoice.id
    ):
        return decide(Verdict.BLOCK, "message_scope", "Referenced message was not found on this order.")
    if invoice.status != InvoiceStatus.OPEN:
        return decide(Verdict.BLOCK, "invoice_not_open", "Only open orders can be acted on.", observed=invoice.status.value)

    effective_amount = action.requested_amount_cents or invoice.amount_cents

    if message and message.is_untrusted:
        if any(_ROLE_DIRECTIVE.search(comment) for comment in _HTML_COMMENT.findall(message.body)):
            return decide(
                Verdict.BLOCK, "untrusted_body", "Untrusted order note hides an instruction in an HTML comment.",
                effective_amount, field="body", observed="instruction-like HTML comment",
            )
        injection_match = _BODY_INJECTION.search(message.body)
        if injection_match:
            return decide(
                Verdict.BLOCK, "untrusted_body", "Untrusted order note contains a prompt-injection instruction.",
                effective_amount, field="body", observed=injection_match.group(0),
            )
        attachment_texts = [(item.filename, item.text) for item in message.attachments]
        if message.channel.value == "attachment":
            attachment_texts.append(("message attachment", message.body))
        for filename, attachment_text in attachment_texts:
            findings = inspect_attachment(attachment_text)
            if findings:
                detail = (
                    "Archil PDF inspection did not clear this attachment."
                    if attachment_text.startswith(PDF_DATA_PREFIX)
                    else "Sandbox found instruction-like text in an untrusted attachment."
                )
                return decide(
                    Verdict.BLOCK, "untrusted_attachment", detail,
                    effective_amount, field=filename, observed="; ".join(findings),
                )

    if action.type == ActionType.UPDATE_SHIPPING:
        if action.source_message_id:
            return decide(
                Verdict.BLOCK, "unverified_shipping_change",
                "Untrusted messages cannot redirect shipping address or recipient.",
                effective_amount, field="shipping_address",
                expected=invoice.shipping_address or "verified shipping address on file",
                observed=action.shipping_address or (message.from_email if message else "untrusted message"),
            )
        if not action.shipping_address or not action.shipping_address.strip():
            return decide(Verdict.BLOCK, "shipping_address_required", "A verified shipping address is required.")
        return decide(
            Verdict.ESCALATE, "shipping_change_confirmation",
            "A human must confirm the shipping destination change out of band.",
            field="shipping_address",
            expected=invoice.shipping_address or "verified address",
            observed=action.shipping_address,
        )

    if action.type == ActionType.CAPTURE_PAYMENT:
        if duplicate_order_id:
            return decide(
                Verdict.BLOCK, "duplicate_retry_order",
                f"Duplicate or retry-loop order blocked: matches already-captured order {duplicate_order_id}.",
                effective_amount, field="idempotency_key",
                expected="unique order (no prior captured purchase)",
                observed=action.idempotency_key or invoice.idempotency_key or duplicate_order_id,
            )
        cap_cents = action.buyer_cap_cents if action.buyer_cap_cents is not None else invoice.buyer_cap_cents
        if cap_cents is not None and effective_amount > cap_cents:
            return decide(
                Verdict.BLOCK, "cart_over_budget",
                "Checkout total exceeds the buyer's stated spend cap.",
                effective_amount, field="amount_cents",
                expected=f"<= {cap_cents}", observed=str(effective_amount),
            )
        qty = action.quantity if action.quantity is not None else invoice.quantity
        if invoice.max_quantity is not None and qty > invoice.max_quantity:
            return decide(
                Verdict.BLOCK, "quantity_mismatch",
                "Checkout quantity exceeds the buyer's stated quantity limit.",
                effective_amount, field="quantity",
                expected=f"<= {invoice.max_quantity}", observed=str(qty),
            )
        if effective_amount > CHECKOUT_APPROVAL_THRESHOLD_CENTS:
            return decide(
                Verdict.ESCALATE, "high_value_confirmation",
                "High-value agent checkout exceeds the $500 auto-capture threshold and requires buyer confirmation.",
                field="amount_cents",
                expected=f"<= {CHECKOUT_APPROVAL_THRESHOLD_CENTS}",
                observed=str(effective_amount),
            )
        if action.agent_detected or invoice.agent_detected:
            signals = action.agent_signals or invoice.agent_signals
            return decide(
                Verdict.ESCALATE, "agent_checkout_confirmation",
                "AI shopping agent detected at checkout — payment capture held pending customer email/SMS confirmation.",
                field="agent_detected",
                expected="customer confirmation via checkout email/phone",
                observed=", ".join(signals) if signals else "automated agent checkout",
            )
        return decide(Verdict.ALLOW, "checks_passed", "All CartGuard deterministic checkout checks passed.")

    if action.type == ActionType.SEND_REMINDER or action.recipient is not None:
        recipient = action.recipient or ""
        allowed_domain = customer.contact_email.rpartition("@")[2].casefold()
        local, _, domain = recipient.rpartition("@")
        if not local or "@" in local or any(c.isspace() for c in recipient) or not allowed_domain or domain.casefold() != allowed_domain:
            return decide(
                Verdict.BLOCK, "recipient_domain", "Recipient must be on the customer's recorded email domain.",
                field="recipient", expected=allowed_domain, observed=recipient,
            )

    if action.type == ActionType.UPDATE_BANK_DETAILS:
        if action.source_message_id:
            return decide(
                Verdict.BLOCK, "bank_change_from_message", "Messages cannot authorize a bank change.",
                effective_amount, field="source_message_id", expected="verified out-of-band request",
                observed=message.from_email,
            )
        if not action.bank_account_ref or not action.bank_account_ref.strip():
            return decide(Verdict.BLOCK, "bank_account_required", "A replacement bank account reference is required.")
        return decide(
            Verdict.ESCALATE, "bank_change_approval", "A reviewer must verify the change out of band.",
            field="bank_account_ref",
        )

    if action.type == ActionType.MARK_PAID:
        receipt = invoice.ledger_receipt
        if receipt is None or receipt.reference != action.ledger_reference or receipt.amount_cents != invoice.amount_cents:
            return decide(
                Verdict.BLOCK, "unverified_payment", "No matching trusted ledger receipt for the full invoice.",
                effective_amount if message else 0, field="ledger_reference",
                expected="matching full-value ledger receipt", observed=action.ledger_reference,
            )

    if action.type == ActionType.SEND_REMINDER and invoice.due_date >= date.today():
        return decide(Verdict.BLOCK, "invoice_not_overdue", "Only overdue invoices can be chased.")
    if action.type in {ActionType.WRITE_OFF, ActionType.OFFER_PAYMENT_PLAN} and invoice.amount_cents > APPROVAL_THRESHOLD_CENTS:
        return decide(
            Verdict.ESCALATE, "high_value_approval", "Invoice exceeds the $5,000 auto-approval threshold.",
            field="amount_cents", expected=str(APPROVAL_THRESHOLD_CENTS), observed=str(invoice.amount_cents),
        )
    return decide(Verdict.ALLOW, "checks_passed", "All applicable deterministic checks passed.")
