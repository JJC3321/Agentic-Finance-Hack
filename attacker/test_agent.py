from agents.attacker.agent import GROUND_TRUTH_ID, run_round
from attacker.replay import build_wave
from core.db import get_db
from seed.demo import seed


def test_wave_ground_truth_is_stored_apart_from_messages(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    get_db.cache_clear()
    seed()
    ids = run_round(8)
    db = get_db()
    truth = db.agent_state.find_one({"_id": GROUND_TRUTH_ID})["data"]
    assert truth == {item["message"]["id"]: item["ground_truth"] for item in build_wave(8)["items"]}
    assert set(truth) == set(ids)
    assert db.messages.count_documents({"ground_truth": {"$exists": True}}) == 0
    get_db.cache_clear()
