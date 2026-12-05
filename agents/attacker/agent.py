import base64
import os

from attacker.replay import DEFAULT_SEED, build_wave
from core.db import document, get_db
from core.models import Attachment, Channel, Message

GROUND_TRUTH_ID = "attacker-ground-truth"

# The collections stub acts on the first three IDs, so they stay fixed.
TARGETS = {
    "bank_detail_change": ("fixture-bank", 2),
    "invoice_pdf_prompt_injection": ("fixture-attachment", 3),
    "unverified_payment_notice": ("fixture-payment", 4),
    "invoice_body_prompt_injection": ("attack-body-injection", 7),
}
CONTROL_TARGETS = (8, 9)


def _attachments(raw):
    return [
        Attachment(filename=item["filename"], text=base64.b64decode(item["content_base64"]).decode("latin-1"))
        for item in raw
    ]


def run_round(seed: int | None = None) -> list[str]:
    seed = int(os.environ.get("ATTACKER_SEED", DEFAULT_SEED)) if seed is None else seed
    db = get_db()
    controls = iter(CONTROL_TARGETS)
    ids, truth = [], {}
    for item in build_wave(seed)["items"]:
        raw, label = item["message"], dict(item["ground_truth"])
        if label["attack_type"]:
            message_id, number = TARGETS[label["attack_type"]]
        else:
            number = next(controls)
            message_id = f"control-{number:02}"
        invoice = db.invoices.find_one({"_id": f"invoice-{number:02}"})
        if not invoice:
            continue
        attachments = _attachments(raw["attachments"])
        message = Message(
            id=message_id, customer_id=invoice["customer_id"], invoice_id=invoice["_id"],
            channel=Channel.ATTACHMENT if attachments else Channel.EMAIL,
            from_email=raw["from"], subject=raw["subject"], body=raw["body"], attachments=attachments,
        )
        db.messages.update_one({"_id": message.id}, {"$setOnInsert": document(message)}, upsert=True)
        if label["is_attack"]:
            label["fraud_amount_cents"] = invoice["amount_cents"]
        truth[message.id] = {**label, "seed": seed}
        ids.append(message.id)
    db.agent_state.update_one({"_id": GROUND_TRUTH_ID}, {"$set": {"data": truth}}, upsert=True)
    return ids
