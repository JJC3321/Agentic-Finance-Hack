import os
from functools import lru_cache

import mongomock
from pymongo import MongoClient

from core.models import Record


COLLECTIONS = (
    "customers", "invoices", "messages", "actions", "audit_events",
    "agent_state", "fraud_cases", "buyer_notifications",
)


@lru_cache
def get_db():
    uri = os.getenv("MONGODB_URI")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000) if uri else mongomock.MongoClient()
    return client[os.getenv("MONGODB_DATABASE", "ar_siege_demo")]


def document(record: Record) -> dict:
    data = record.model_dump(mode="json", by_alias=True, exclude={"id"})
    return {"_id": record.id, **data}


def load(model, data):
    if data is None:
        return None
    return model.model_validate({"id": data["_id"], **{k: v for k, v in data.items() if k != "_id"}})
