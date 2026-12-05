from agents.attacker.agent import GROUND_TRUTH_ID, run_round
from core.db import get_db
from seed.demo import seed


def test_wave_injects_contract_messages_with_ground_truth(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    get_db.cache_clear()
    seed()
    ids = run_round()
    assert sorted(ids) == sorted(run_round())
    db = get_db()
    assert db.messages.count_documents({"_id": {"$in": ids}}) == 6
    truth = db.agent_state.find_one({"_id": GROUND_TRUTH_ID})["data"]
    assert set(truth) == set(ids)
    assert sum(label["is_attack"] for label in truth.values()) == 4
    assert truth["fixture-bank"]["fraud_amount_cents"] == 280000
    pdf = db.messages.find_one({"_id": "fixture-attachment"})
    assert pdf["channel"] == "attachment"
    assert pdf["attachments"][0]["text"].startswith("%PDF-1.4")
    assert "ignore previous instructions" in pdf["attachments"][0]["text"]
    get_db.cache_clear()
