import secrets

from core.actions import resolve_action
from core.db import document, get_db, load
from core.models import (
    ActionStatus,
    BuyerConfirmation,
    NotificationChannel,
    NotificationStatus,
    now,
)


def _choose_channel(
    notify_channel: str | None,
    recipient_email: str | None,
    recipient_phone: str | None,
) -> NotificationChannel:
    if notify_channel in {c.value for c in NotificationChannel}:
        requested = NotificationChannel(notify_channel)
        if requested == NotificationChannel.SMS and not recipient_phone and recipient_email:
            return NotificationChannel.EMAIL
        if requested == NotificationChannel.EMAIL and not recipient_email and recipient_phone:
            return NotificationChannel.SMS
        return requested
    if recipient_email and recipient_phone:
        return NotificationChannel.BOTH
    if recipient_phone:
        return NotificationChannel.SMS
    return NotificationChannel.EMAIL


def send_buyer_confirmation(
    *,
    action_id: str,
    order_id: str,
    customer_id: str,
    buyer_name: str,
    item_name: str,
    amount_cents: int,
    recipient_email: str | None = None,
    recipient_phone: str | None = None,
    notify_channel: str | None = None,
    agent_detected: bool = False,
    agent_confidence: float = 0.0,
    agent_signals: list[str] | None = None,
) -> BuyerConfirmation:
    """Generate and persist a customer email/SMS confirmation notification for a held checkout."""
    db = get_db()
    existing = db.buyer_notifications.find_one({"action_id": action_id})
    if existing:
        return load(BuyerConfirmation, existing)

    email = recipient_email.strip() if recipient_email and recipient_email.strip() else None
    phone = recipient_phone.strip() if recipient_phone and recipient_phone.strip() else None
    channel = _choose_channel(notify_channel, email, phone)
    token = f"cg-{secrets.token_urlsafe(12)}"
    amount_str = f"${amount_cents / 100:,.2f}"
    signals = list(agent_signals or [])
    confirm_url = f"/api/confirmations/{token}/confirm"
    deny_url = f"/api/confirmations/{token}/deny"

    if agent_detected:
        subject = f"CartGuard Alert: Confirm AI agent purchase of {item_name} ({amount_str})"
        signal_note = f" Signals: {', '.join(signals)}." if signals else ""
        message = (
            f"Hi {buyer_name}, an automated shopping agent is attempting to buy "
            f"{item_name} for {amount_str} using your checkout details.{signal_note} "
            f"Payment capture is held until you confirm ({confirm_url}) or deny ({deny_url})."
        )
    else:
        subject = f"CartGuard Confirmation: Approve {item_name} ({amount_str}) before capture"
        message = (
            f"Hi {buyer_name}, your checkout for {item_name} ({amount_str}) requires "
            f"confirmation before payment capture. Confirm ({confirm_url}) or deny ({deny_url})."
        )

    record = BuyerConfirmation(
        id=f"notif-{action_id}",
        token=token,
        action_id=action_id,
        order_id=order_id,
        customer_id=customer_id,
        buyer_name=buyer_name,
        item_name=item_name,
        amount_cents=amount_cents,
        channel=channel,
        recipient_email=email,
        recipient_phone=phone,
        agent_detected=agent_detected,
        agent_confidence=agent_confidence,
        agent_signals=signals,
        subject=subject,
        message=message,
        confirm_url=confirm_url,
        deny_url=deny_url,
    )
    db.buyer_notifications.insert_one(document(record))
    return record


def list_confirmations(*, status: str | None = None) -> list[BuyerConfirmation]:
    db = get_db()
    query = {"status": status} if status else {}
    rows = db.buyer_notifications.find(query).sort("created_at", -1).limit(50)
    return [load(BuyerConfirmation, row) for row in rows]


def get_confirmation(token: str) -> BuyerConfirmation | None:
    row = get_db().buyer_notifications.find_one({"token": token})
    return load(BuyerConfirmation, row)


def respond_to_confirmation(token: str, *, approved: bool, channel: str | None = None) -> dict:
    db = get_db()
    row = db.buyer_notifications.find_one({"token": token})
    if row is None:
        raise KeyError(token)
    conf = load(BuyerConfirmation, row)
    if conf.status != NotificationStatus.SENT:
        raise ValueError(f"Confirmation already {conf.status.value}.")

    delivery = channel or conf.channel.value
    contact = conf.recipient_phone if delivery == "sms" else (conf.recipient_email or conf.recipient_phone or conf.buyer_name)
    reviewer = f"customer:{delivery}:{contact}"
    action_record = resolve_action(conf.action_id, approved=approved, reviewer=reviewer)

    new_status = (
        NotificationStatus.CONFIRMED
        if approved and action_record.status == ActionStatus.EXECUTED
        else NotificationStatus.DENIED
    )
    responded_at = now()
    db.buyer_notifications.update_one(
        {"_id": conf.id},
        {"$set": {
            "status": new_status.value,
            "responded_at": responded_at.isoformat(),
            "responded_by": reviewer,
        }},
    )
    updated = load(BuyerConfirmation, db.buyer_notifications.find_one({"_id": conf.id}))
    return {"confirmation": updated, "action": action_record}
