from unittest.mock import Mock

import pytest

from core import fraud
from core.db import get_db
from seed.demo import seed
from seed.vector_index import ensure_vector_index


@pytest.fixture(autouse=True)
def isolated_demo(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    get_db.cache_clear()
    yield
    get_db.cache_clear()


def test_local_cosine_ranks_and_filters_seeded_fraud_cases():
    seed()
    cases = get_db().fraud_cases
    example = cases.find_one({"_id": "remittance-redirect"})
    matches = fraud.similar_fraud_cases(example["summary"], limit=2)
    assert matches[0]["_id"] == example["_id"]
    assert matches[0]["score"] == pytest.approx(1.0)
    assert len(matches) == 2
    assert all(
        case["rule_id"] == "recipient_domain"
        for case in fraud.similar_fraud_cases(example["summary"], rule_id="recipient_domain")
    )
    assert fraud.similar_fraud_cases("...") == []


def test_atlas_vector_query_matches_the_index_definition(monkeypatch):
    collection = Mock()
    collection.list_search_indexes.return_value = iter([])
    monkeypatch.setattr("seed.vector_index.get_db", lambda: Mock(fraud_cases=collection))
    assert ensure_vector_index() == fraud.VECTOR_INDEX
    index = collection.create_search_index.call_args.args[0].document
    assert index["type"] == "vectorSearch"

    monkeypatch.setenv("MONGODB_URI", "mock-atlas")
    monkeypatch.setattr(fraud, "get_db", lambda: Mock(fraud_cases=collection))
    match = {"_id": "past-case", "rule_id": "unverified_payment", "summary": "Payment missing from ledger.", "score": 0.9}
    collection.aggregate.return_value = [match]
    assert fraud.similar_fraud_cases("unverified payment", rule_id="unverified_payment", limit=1) == [match]
    search = collection.aggregate.call_args.args[0][0]["$vectorSearch"]
    vector, field_filter = index["definition"]["fields"]
    assert search["index"] == index["name"]
    assert search["path"] == vector["path"]
    assert len(search["queryVector"]) == vector["numDimensions"]
    assert search["filter"] == {field_filter["path"]: "unverified_payment"}
    collection.find.assert_not_called()
