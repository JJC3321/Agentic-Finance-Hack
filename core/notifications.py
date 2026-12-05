import base64
import json
import os
import secrets
import smtplib
import time
from email.message import EmailMessage
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from core.actions import resolve_action
from core.chargeback import consent_statement, sign_receipt
from core.db import document, get_db, load
from core.models import (
    ActionStatus,
    BuyerConfirmation,
    DeliveryStatus,
    NotificationChannel,
    NotificationStatus,
    PublicBuyerConfirmation,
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


def _public_base_url() -> str:
    return os.getenv("CARTGUARD_PUBLIC_URL", "").strip().rstrip("/")


RESEND_MAX_ATTEMPTS = 4
RESEND_TIMEOUT_SECONDS = 10
# Keep every attempt inside Checkout Lab's 45s request timeout.
RESEND_TOTAL_BUDGET_SECONDS = 25.0
_RESEND_MAX_BACKOFF_SECONDS = 5.0


def default_buyer_email() -> str | None:
    """Demo inbox used when a checkout has no email (Resend's test sender only delivers to its account owner)."""
    return os.getenv("CARTGUARD_DEFAULT_BUYER_EMAIL", "").strip() or None


def _resend_error_detail(exc: HTTPError) -> str:
    try:
        body = json.loads(exc.read().decode() or "{}")
    except Exception:
        body = {}
    message = body.get("message") if isinstance(body, dict) else None
    return f"HTTP {exc.code}: {message}" if message else f"HTTP {exc.code}"


def _resend_backoff(attempt: int, exc: HTTPError | None = None) -> float:
    retry_after = exc.headers.get("retry-after") if exc is not None and exc.headers else None
    try:
        delay = float(retry_after) if retry_after else 0.5 * 2 ** attempt
    except ValueError:
        delay = 0.5 * 2 ** attempt
    return min(max(delay, 0.0), _RESEND_MAX_BACKOFF_SECONDS)


def _send_resend_email(resend_key: str, recipient: str, subject: str, body: str) -> tuple[DeliveryStatus, str]:
    sender = os.getenv("RESEND_FROM", "CartGuard <onboarding@resend.dev>").strip()
    payload = json.dumps({"from": sender, "to": [recipient], "subject": subject, "text": body}).encode()
    headers = {
        "Authorization": f"Bearer {resend_key}",
        "Content-Type": "application/json",
        "User-Agent": "CartGuard-Demo/1.0",
        # Retries reuse the key so Resend never sends the same confirmation twice.
        "Idempotency-Key": f"cartguard-{secrets.token_hex(12)}",
    }
    error = "no response"
    deadline = time.monotonic() + RESEND_TOTAL_BUDGET_SECONDS
    attempts = 0
    while attempts < RESEND_MAX_ATTEMPTS:
        remaining = deadline - time.monotonic()
        if remaining < 1:
            break
        attempts += 1
        retry_exc: HTTPError | None = None
        try:
            req = Request("https://api.resend.com/emails", data=payload, headers=headers, method="POST")
            with urlopen(req, timeout=min(RESEND_TIMEOUT_SECONDS, remaining)) as resp:
                if 200 <= resp.status < 300:
                    return DeliveryStatus.SENT, f"Email delivered via Resend to {recipient}."
                error = f"HTTP {resp.status}"
        except HTTPError as exc:
            error = _resend_error_detail(exc)
            if exc.code != 429 and exc.code < 500:
                return DeliveryStatus.FAILED, f"Resend email delivery failed: {error}"
            retry_exc = exc
        except Exception as exc:  # Timeouts, resets and malformed responses are all transient.
            error = str(getattr(exc, "reason", None) or exc) or type(exc).__name__
        if attempts < RESEND_MAX_ATTEMPTS:
            time.sleep(min(_resend_backoff(attempts - 1, retry_exc), max(deadline - time.monotonic() - 1, 0)))
    return DeliveryStatus.FAILED, f"Resend email delivery failed after {attempts} attempts: {error}"


def _send_email_transport(recipient: str, subject: str, body: str) -> tuple[DeliveryStatus, str]:
    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_key:
        return _send_resend_email(resend_key, recipient, subject, body)

    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if smtp_host:
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER", "").strip()
        smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
        sender = os.getenv("SMTP_FROM", smtp_user or "cartguard@localhost").strip()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg.set_content(body)
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=8) as server:
                if smtp_port == 587:
                    server.starttls()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
            return DeliveryStatus.SENT, f"Email delivered via SMTP to {recipient}."
        except Exception as exc:
            return DeliveryStatus.FAILED, f"SMTP email delivery failed: {exc}"

    return DeliveryStatus.PREVIEW, "Preview only: no SMTP or Resend email transport configured."


def _send_sms_transport(recipient: str, body: str) -> tuple[DeliveryStatus, str]:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    sender = os.getenv("TWILIO_FROM_NUMBER", "").strip()
    if sid and token and sender:
        auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
        data = urlencode({"To": recipient, "From": sender, "Body": body}).encode()
        req = Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            data=data,
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=8) as resp:
                if 200 <= resp.status < 300:
                    return DeliveryStatus.SENT, f"SMS delivered via Twilio to {recipient}."
                return DeliveryStatus.FAILED, f"Twilio returned HTTP {resp.status}."
        except Exception as exc:
            return DeliveryStatus.FAILED, f"Twilio SMS delivery failed: {exc}"

    return DeliveryStatus.PREVIEW, "Preview only: no Twilio SMS transport configured."


def _deliver_notification(
    channel: NotificationChannel,
    recipient_email: str | None,
    recipient_phone: str | None,
    subject: str,
    body: str,
    sms_body: str | None = None,
) -> tuple[DeliveryStatus, str]:
    results: list[tuple[DeliveryStatus, str]] = []
    if channel in {NotificationChannel.EMAIL, NotificationChannel.BOTH} and recipient_email:
        results.append(_send_email_transport(recipient_email, subject, body))
    if channel in {NotificationChannel.SMS, NotificationChannel.BOTH} and recipient_phone:
        results.append(_send_sms_transport(recipient_phone, sms_body or body))
    if not results:
        return DeliveryStatus.PREVIEW, "Preview only: no recipient contact or outbound transport configured."
    statuses = {st for st, _ in results}
    detail = " ".join(msg for _, msg in results)
    if DeliveryStatus.SENT in statuses and DeliveryStatus.FAILED not in statuses:
        return DeliveryStatus.SENT, detail
    if DeliveryStatus.FAILED in statuses:
        return DeliveryStatus.FAILED, detail
    return DeliveryStatus.PREVIEW, detail


def _hydrate_quantity(row: dict) -> dict:
    if row.get("quantity") is not None:
        return row
    db = get_db()
    qty = None
    action_id = row.get("action_id")
    if action_id:
        action_doc = db.actions.find_one({"_id": action_id})
        if action_doc:
            qty = (action_doc.get("proposal") or {}).get("quantity")
    if qty is None:
        order_id = row.get("order_id")
        if order_id:
            order_doc = db.invoices.find_one({"_id": order_id})
            if order_doc:
                qty = order_doc.get("quantity")
    return {**row, "quantity": qty if qty is not None else 1}


def _load_confirmation(row: dict | None) -> BuyerConfirmation | None:
    if row is None:
        return None
    data = _hydrate_quantity(row).copy()
    data.pop("sms_token", None)
    conf = load(BuyerConfirmation, data)
    if not conf.consent_statement:
        conf.consent_statement = consent_statement(conf)
    return conf


def public_confirmation(notification: BuyerConfirmation | dict) -> PublicBuyerConfirmation:
    """Return a merchant-safe notification summary with no buyer capability token or private links."""
    conf = notification if isinstance(notification, BuyerConfirmation) else _load_confirmation(notification)
    return PublicBuyerConfirmation(
        id=conf.id,
        action_id=conf.action_id,
        order_id=conf.order_id,
        customer_id=conf.customer_id,
        buyer_name=conf.buyer_name,
        item_name=conf.item_name,
        quantity=conf.quantity,
        amount_cents=conf.amount_cents,
        channel=conf.channel,
        recipient_email=conf.recipient_email,
        recipient_phone=conf.recipient_phone,
        agent_detected=conf.agent_detected,
        agent_confidence=conf.agent_confidence,
        agent_signals=conf.agent_signals,
        subject=conf.subject,
        delivery_status=conf.delivery_status,
        delivery_detail=conf.delivery_detail,
        status=conf.status,
        created_at=conf.created_at,
        responded_at=conf.responded_at,
        responded_by=conf.responded_by,
    )


def send_buyer_confirmation(
    *,
    action_id: str,
    order_id: str,
    customer_id: str,
    buyer_name: str,
    item_name: str,
    amount_cents: int,
    quantity: int = 1,
    recipient_email: str | None = None,
    recipient_phone: str | None = None,
    notify_channel: str | None = None,
    agent_detected: bool = False,
    agent_confidence: float = 0.0,
    agent_signals: list[str] | None = None,
) -> BuyerConfirmation:
    """Generate, optionally deliver via configured transport, and persist a customer confirmation notification."""
    db = get_db()
    existing = db.buyer_notifications.find_one({"action_id": action_id})
    if existing:
        return _load_confirmation(existing)

    email = recipient_email.strip() if recipient_email and recipient_email.strip() else None
    phone = recipient_phone.strip() if recipient_phone and recipient_phone.strip() else None
    channel = _choose_channel(notify_channel, email, phone)
    token = f"cg-{secrets.token_urlsafe(12)}"
    sms_token = f"cg-{secrets.token_urlsafe(12)}" if channel == NotificationChannel.BOTH else None
    amount_str = f"${amount_cents / 100:,.2f}"
    signals = list(agent_signals or [])

    base_url = _public_base_url()
    confirmation_url = f"{base_url}/?confirmation={token}"
    confirm_url = f"{base_url}/?confirmation={token}&intent=confirm"
    deny_url = f"{base_url}/?confirmation={token}&intent=deny"
    confirm_api_url = f"/api/confirmations/{token}/confirm"
    deny_api_url = f"/api/confirmations/{token}/deny"

    item_desc = f"{quantity}x {item_name}" if quantity > 1 else f"{item_name} (qty {quantity})"
    if agent_detected:
        subject = f"CartGuard Alert: Confirm AI agent purchase of {item_desc} ({amount_str})"
        joined_signals = ", ".join(signals)
        signal_note = f" Signals: {joined_signals}." if joined_signals else ""
        message = (
            f"Hi {buyer_name}, an automated shopping agent is attempting to buy "
            f"{item_desc} for {amount_str} using your checkout details.{signal_note} "
            f"Payment capture is held until you review and confirm or deny: {confirmation_url}"
        )
    else:
        subject = f"CartGuard Confirmation: Approve {item_desc} ({amount_str}) before capture"
        message = (
            f"Hi {buyer_name}, your checkout for {item_desc} ({amount_str}) requires "
            f"confirmation before payment capture. Review and confirm or deny: {confirmation_url}"
        )

    delivery_status, delivery_detail = _deliver_notification(
        channel, email, phone, subject, message,
        sms_body=message.replace(token, sms_token) if sms_token else None,
    )

    record = BuyerConfirmation(
        id=f"notif-{action_id}",
        token=token,
        action_id=action_id,
        order_id=order_id,
        customer_id=customer_id,
        buyer_name=buyer_name,
        merchant_name=os.getenv("CARTGUARD_MERCHANT_NAME", "").strip() or "CartGuard",
        item_name=item_name,
        quantity=quantity,
        amount_cents=amount_cents,
        channel=channel,
        recipient_email=email,
        recipient_phone=phone,
        agent_detected=agent_detected,
        agent_confidence=agent_confidence,
        agent_signals=signals,
        subject=subject,
        message=message,
        confirmation_url=confirmation_url,
        confirm_url=confirm_url,
        deny_url=deny_url,
        confirm_api_url=confirm_api_url,
        deny_api_url=deny_api_url,
        delivery_status=delivery_status,
        delivery_detail=delivery_detail,
    )
    record.consent_statement = consent_statement(record)
    row = document(record)
    if sms_token:
        row["sms_token"] = sms_token
    db.buyer_notifications.insert_one(row)
    return record


def list_confirmations(*, status: str | None = None) -> list[PublicBuyerConfirmation]:
    db = get_db()
    query = {"status": status} if status else {}
    rows = db.buyer_notifications.find(query).sort("created_at", -1).limit(50)
    return [public_confirmation(row) for row in rows]


def get_confirmation(token: str) -> BuyerConfirmation | None:
    row = _find_confirmation(token)
    conf = _load_confirmation(row)
    if conf and conf.token != token:
        for field in ("message", "confirmation_url", "confirm_url", "deny_url", "confirm_api_url", "deny_api_url"):
            setattr(conf, field, getattr(conf, field).replace(conf.token, token))
        conf.token = token
    return conf


def _find_confirmation(token: str) -> dict | None:
    return get_db().buyer_notifications.find_one({"$or": [{"token": token}, {"sms_token": token}]})


def respond_to_confirmation(token: str, *, approved: bool, consent: bool = False,
                            channel: str | None = None, ip_address: str | None = None,
                            user_agent: str | None = None, forwarded_for: str | None = None) -> dict:
    db = get_db()
    row = _find_confirmation(token)
    if row is None:
        raise KeyError(token)
    conf = _load_confirmation(row)
    if conf.status != NotificationStatus.SENT:
        raise ValueError(f"Confirmation already {conf.status.value}.")
    if approved and consent is not True:
        raise ValueError("Electronic signature consent is required to confirm this purchase.")

    # New dual-channel notifications have a distinct link per channel; old shared links cannot establish one.
    delivery = ("sms" if token == row["sms_token"] else "email") if row.get("sms_token") else conf.channel.value
    if channel is not None and channel != delivery:
        raise ValueError("The supplied channel does not match this confirmation link.")
    contact = conf.recipient_phone if delivery == "sms" else (conf.recipient_email or conf.recipient_phone or conf.buyer_name)
    reviewer = f"customer:{delivery}:{contact}"
    responded_at = now()
    action_record = resolve_action(
        conf.action_id, approved=approved, reviewer=reviewer,
        signed_receipt=sign_receipt(
            conf, channel=delivery, timestamp=responded_at.isoformat().replace("+00:00", "Z"),
            ip_address=ip_address, user_agent=user_agent, forwarded_for=forwarded_for,
        ) if approved else None,
        agent_detection={
            "agent_detected": conf.agent_detected,
            "agent_confidence": conf.agent_confidence,
            "agent_signals": conf.agent_signals,
        },
        delivery_status=conf.delivery_status.value,
    )

    new_status = (
        NotificationStatus.CONFIRMED
        if approved and action_record.status == ActionStatus.EXECUTED
        else NotificationStatus.DENIED
    )
    db.buyer_notifications.update_one(
        {"_id": conf.id},
        {"$set": {
            "status": new_status.value,
            "responded_at": responded_at.isoformat(),
            "responded_by": reviewer,
        }},
    )
    updated = get_confirmation(token)
    return {"confirmation": updated, "action": action_record}
