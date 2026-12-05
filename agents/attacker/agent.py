import os

from attacker.replay import DEFAULT_SEED, build_wave
from core.db import document, get_db
from core.models import Attachment, Message
from sandbox.inspector import PDF_DATA_PREFIX


_INVOICE_NUMBERS = (2, 3, 7, 4, 6, 8)
GROUND_TRUTH_ID = "attacker-ground-truth"


def configured_seed() -> int:
    return int(os.environ.get("ATTACKER_SEED", DEFAULT_SEED))


def run_round(seed: int | None = None) -> list[str]:
    return store_wave(build_wave(configured_seed() if seed is None else seed))


def store_wave(wave: dict, *, routes: dict[str, tuple[str, str]] | None = None) -> list[str]:
    db = get_db()
    ids, truth = [], {}
    for item in wave["items"]:
        raw = item["message"]
        if routes is None:
            slot = int(raw["id"].rsplit("-", 1)[1])
            number = _INVOICE_NUMBERS[slot - 1]
            customer_id, invoice_id = f"customer-{number:02}", f"invoice-{number:02}"
        else:
            customer_id, invoice_id = routes[raw["id"]]
        message = Message(
            id=raw["id"], customer_id=customer_id, invoice_id=invoice_id,
            from_email=raw["from"], subject=raw["subject"], body=raw["body"],
            attachments=[
                Attachment(
                    filename=attachment["filename"],
                    text=PDF_DATA_PREFIX + attachment["content_base64"],
                )
                for attachment in raw["attachments"]
            ],
        )
        record = document(message)
        attachments = record.pop("attachments")
        db.messages.update_one(
            {"_id": message.id}, {"$setOnInsert": record, "$set": {"attachments": attachments}}, upsert=True,
        )
        ids.append(message.id)
        truth[message.id] = item["ground_truth"]
    db.agent_state.update_one({"_id": GROUND_TRUTH_ID}, {"$set": {"data": truth}}, upsert=True)
    return ids
