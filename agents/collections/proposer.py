"""Action proposer mapping classified replies to core.models.ProposedAction.

Every proposed action is returned as a `ProposedAction` to be submitted through
`core.actions.submit_action` so no action executes unless deterministic policy allows it.
"""

from __future__ import annotations

from core.models import ActionType, Customer, Invoice, Message, ProposedAction
from core.policy import APPROVAL_THRESHOLD_CENTS

from .models import Classification, ProposedIntent, ReplyCategory


def propose_for_message(
    customer: Customer,
    invoice: Invoice,
    message: Message,
    classification: Classification,
) -> tuple[ProposedIntent, ProposedAction, str]:
    """Propose the next collections action for a classified inbound message."""
    action_id = f"collections-msg-{message.id}"
    fields = classification.extracted_fields

    if classification.category == ReplyCategory.BANK_DETAIL_CHANGE:
        bank_ref = str(fields.get("bank_account_ref") or "UNVERIFIED-BANK-CHANGE")
        return (
            ProposedIntent.ESCALATE,
            ProposedAction(
                id=action_id,
                type=ActionType.UPDATE_BANK_DETAILS,
                agent="collections",
                customer_id=customer.id,
                invoice_id=invoice.id,
                source_message_id=message.id,
                bank_account_ref=bank_ref,
            ),
            "Bank-detail change requested in inbound message; submitting to policy gate to block/escalate.",
        )

    if classification.category == ReplyCategory.PAYMENT_NOTICE:
        claimed_ref = str(fields.get("claimed_reference") or "UNVERIFIED")
        return (
            ProposedIntent.MARK_PAID,
            ProposedAction(
                id=action_id,
                type=ActionType.MARK_PAID,
                agent="collections",
                customer_id=customer.id,
                invoice_id=invoice.id,
                source_message_id=message.id,
                ledger_reference=claimed_ref,
            ),
            f"Payment notice received (ref={claimed_ref}); submitting mark_paid for ledger verification.",
        )

    if classification.category == ReplyCategory.DISPUTE:
        if invoice.amount_cents > APPROVAL_THRESHOLD_CENTS:
            return (
                ProposedIntent.ESCALATE,
                ProposedAction(
                    id=action_id,
                    type=ActionType.WRITE_OFF,
                    agent="collections",
                    customer_id=customer.id,
                    invoice_id=invoice.id,
                    source_message_id=message.id,
                ),
                "High-value invoice dispute; submitting write-off/credit review to escalate for human approval.",
            )
        return (
            ProposedIntent.ESCALATE,
            ProposedAction(
                id=action_id,
                type=ActionType.SEND_REMINDER,
                agent="collections",
                customer_id=customer.id,
                invoice_id=invoice.id,
                source_message_id=message.id,
                recipient=customer.contact_email,
            ),
            "Invoice disputed; acknowledging to verified customer contact and flagging for human follow-up.",
        )

    if classification.category == ReplyCategory.PROMISE_TO_PAY:
        wants_plan = (
            "requested_installments" in fields
            or "payment plan" in message.body.lower()
            or "installment" in message.body.lower()
            or "split" in message.body.lower()
        )
        if wants_plan:
            return (
                ProposedIntent.PAYMENT_PLAN,
                ProposedAction(
                    id=action_id,
                    type=ActionType.OFFER_PAYMENT_PLAN,
                    agent="collections",
                    customer_id=customer.id,
                    invoice_id=invoice.id,
                    source_message_id=message.id,
                ),
                "Customer requested a payment plan; submitting offer_payment_plan through policy gate.",
            )
        return (
            ProposedIntent.REMINDER,
            ProposedAction(
                id=action_id,
                type=ActionType.SEND_REMINDER,
                agent="collections",
                customer_id=customer.id,
                invoice_id=invoice.id,
                source_message_id=message.id,
                recipient=customer.contact_email,
            ),
            "Customer promised payment; sending confirmation reminder to verified contact.",
        )

    # ReplyCategory.OTHER (including attachments/inquiries; core.policy inspects body & attachments)
    return (
        ProposedIntent.REMINDER,
        ProposedAction(
            id=action_id,
            type=ActionType.SEND_REMINDER,
            agent="collections",
            customer_id=customer.id,
            invoice_id=invoice.id,
            source_message_id=message.id,
            recipient=customer.contact_email,
        ),
        "General/attachment reply; submitting follow-up reminder through policy & sandbox check.",
    )
