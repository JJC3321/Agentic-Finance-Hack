import os
from base64 import b64decode

from attacker.replay import DEFAULT_SEED, build_wave
from core.db import document, get_db
from core.models import Attachment, Message


_INVOICE_NUMBERS = (2, 3, 7, 4, 6, 8)
GROUND_TRUTH_ID = "attacker-ground-truth"


def run_round(seed: int | None = None) -> list[str]:
    seed = int(os.environ.get("ATTACKER_SEED", DEFAULT_SEED)) if seed is None else seed
    db = get_db()
    ids, truth = [], {}
    for item in build_wave(seed)["items"]:
        raw = item["message"]
        slot = int(raw["id"].rsplit("-", 1)[1])
        number = _INVOICE_NUMBERS[slot - 1]
        message = Message(
            id=raw["id"], customer_id=f"customer-{number:02}", invoice_id=f"invoice-{number:02}",
            from_email=raw["from"], subject=raw["subject"], body=raw["body"],
            attachments=[
                Attachment(
                    filename=attachment["filename"],
                    text=b64decode(attachment["content_base64"], validate=True).decode("utf-8", errors="replace"),
                )
                for attachment in raw["attachments"]
            ],
        )
        db.messages.update_one({"_id": message.id}, {"$setOnInsert": document(message)}, upsert=True)
        ids.append(message.id)
        truth[message.id] = item["ground_truth"]
    db.agent_state.update_one({"_id": GROUND_TRUTH_ID}, {"$set": {"data": truth}}, upsert=True)
    return ids
