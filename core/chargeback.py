from hashlib import sha256
from hmac import compare_digest
import json

from core.models import BuyerConfirmation


def consent_statement(conf: BuyerConfirmation) -> str:
    dollars, cents = divmod(conf.amount_cents, 100)
    return (
        "I consent to use an electronic signature and receive an electronic record of this confirmation. "
        f"I authorize {conf.merchant_name} to charge ${dollars:,}.{cents:02d} USD total "
        f"for {conf.item_name} (quantity: {conf.quantity})."
    )


def receipt_digest(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def verify_receipt(receipt: dict) -> bool:
    try:
        return compare_digest(receipt_digest(receipt["payload"]), receipt["sha256"])
    except (KeyError, TypeError, ValueError):
        return False


def sign_receipt(conf: BuyerConfirmation, *, channel: str, timestamp: str, ip_address: str | None,
                 user_agent: str | None, forwarded_for: str | None) -> dict:
    payload = {
        "version": 1,
        "action_id": conf.action_id,
        "order_terms": {
            "order_id": conf.order_id,
            "merchant": conf.merchant_name,
            "item": conf.item_name,
            "quantity": conf.quantity,
            "amount_cents": conf.amount_cents,
            "currency": "USD",
        },
        "consent_statement": conf.consent_statement,
        "confirmed_at": timestamp,
        "identity_proof": {
            "method": "confirmation_link",
            "channel": channel,
            "customer_id": conf.customer_id,
            "buyer_name": conf.buyer_name,
            "recipient_email": conf.recipient_email if channel in {"email", "both"} else None,
            "recipient_phone": conf.recipient_phone if channel in {"sms", "both"} else None,
            "ip_address": ip_address,
            "user_agent": user_agent,
            **({"forwarded_for": forwarded_for} if forwarded_for is not None else {}),
        },
    }
    return {"payload": payload, "sha256": receipt_digest(payload)}
