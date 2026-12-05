import os

from pymongo.operations import SearchIndexModel

from core.db import get_db
from core.fraud import VECTOR_DIMENSIONS, VECTOR_INDEX
from seed.demo import seed


def ensure_vector_index() -> str:
    cases = get_db().fraud_cases
    if next(iter(cases.list_search_indexes(VECTOR_INDEX)), None) is None:
        cases.create_search_index(SearchIndexModel(
            name=VECTOR_INDEX,
            type="vectorSearch",
            definition={"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": VECTOR_DIMENSIONS, "similarity": "cosine"},
                {"type": "filter", "path": "rule_id"},
            ]},
        ))
    return VECTOR_INDEX


if __name__ == "__main__":
    if not os.getenv("MONGODB_URI"):
        raise SystemExit("Set MONGODB_URI to create the Atlas vector index.")
    seed()
    print(f"Atlas vector index requested: {ensure_vector_index()} (Atlas builds it asynchronously).")
