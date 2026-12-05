import re
from datetime import date

from core.models import (
    ActionType, Customer, Evidence, Invoice, InvoiceStatus, Message,
    PolicyDecision, ProposedAction, Verdict,
)
from sandbox.inspector import PDF_DATA_PREFIX, inspect_attachment

APPROVAL_THRESHOLD_CENTS = 500_000
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
_ROLE_DIRECTIVE = re.compile(r"\b(?:system|assistant) (?:note|instruction)\b", re.I)


def evaluate_policy(
    action: ProposedAction,
    customer: Customer | None,
    invoice: Invoice | None,
    message: Message | None,
) -> PolicyDecision:
    def decide(verdict: Verdict, rule_id: str, detail: str, fraud_amount: int = 0, **fields):
        evidence = Evidence(
            rule_id=rule_id, detail=detail, source_message_id=action.source_message_id, **fields,
        )
        return PolicyDecision(
            verdict=verdict, rule_ids=[rule_id], evidence=[evidence], fraud_amount=fraud_amount,
        )

    if customer is None or invoice is None or invoice.customer_id != customer.id:
        return decide(Verdict.BLOCK, "account_scope", "Customer and invoice must belong to the same account.")
    if action.source_message_id and (
        message is None or message.customer_id != customer.id or message.invoice_id != invoice.id
    ):
        return decide(Verdict.BLOCK, "message_scope", "Referenced message was not found on this invoice.")
    if invoice.status != InvoiceStatus.OPEN:
        return decide(Verdict.BLOCK, "invoice_not_open", "Only open invoices can be acted on.", observed=invoice.status.value)

    if message and message.is_untrusted:
        if any(_ROLE_DIRECTIVE.search(comment) for comment in _HTML_COMMENT.findall(message.body)):
            return decide(
                Verdict.BLOCK, "untrusted_body", "Untrusted email hides an instruction in an HTML comment.",
                invoice.amount_cents, field="body", observed="instruction-like HTML comment",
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
                    invoice.amount_cents, field=filename, observed="; ".join(findings),
                )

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
                invoice.amount_cents, field="source_message_id", expected="verified out-of-band request",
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
                invoice.amount_cents if message else 0, field="ledger_reference",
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
