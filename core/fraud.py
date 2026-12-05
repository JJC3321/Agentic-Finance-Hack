import logging
import os
import re
from hashlib import blake2b
from math import sqrt

from pymongo.errors import OperationFailure

from core.db import get_db

VECTOR_DIMENSIONS = 128
VECTOR_INDEX = "fraud_case_embedding_v1"
_WORD = re.compile(r"[a-z0-9]+")
_log = logging.getLogger(__name__)


def embed_text(text: str) -> list[float]:
    vector = [0.0] * VECTOR_DIMENSIONS
    for word in _WORD.findall(text.casefold()):
        index = int.from_bytes(blake2b(word.encode(), digest_size=8).digest(), "big") % VECTOR_DIMENSIONS
        vector[index] += 1.0
    length = sqrt(sum(value * value for value in vector)) or 1.0
    return [value / length for value in vector]


def similar_fraud_cases(text: str, *, rule_id: str | None = None, limit: int = 3) -> list[dict]:
    if limit < 1:
        return []
    cases = get_db().fraud_cases
    query = embed_text(text)
    if not any(query):
        return []
    filters = {"rule_id": rule_id} if rule_id is not None else {}
    if os.getenv("MONGODB_URI"):
        vector_search = {
            "index": VECTOR_INDEX, "path": "embedding", "queryVector": query,
            "numCandidates": max(100, limit * 20), "limit": limit,
        }
        if filters:
            vector_search["filter"] = filters
        try:
            matches = list(cases.aggregate([
                {"$vectorSearch": vector_search},
                {"$project": {"rule_id": 1, "summary": 1, "score": {"$meta": "vectorSearchScore"}}},
            ]))
        except OperationFailure as error:
            _log.warning("Atlas fraud vector lookup unavailable (code %s); using local cosine.", error.code)
        else:
            if matches:
                return matches

    scored = []
    for case in cases.find(filters):
        embedding = case.get("embedding", [])
        if len(embedding) == VECTOR_DIMENSIONS:
            score = sum(left * right for left, right in zip(query, embedding))
            scored.append({
                "_id": case["_id"], "rule_id": case["rule_id"], "summary": case["summary"], "score": score,
            })
    return sorted(scored, key=lambda case: (-case["score"], case["_id"]))[:limit]
