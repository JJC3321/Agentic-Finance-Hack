from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import app
from attacker.replay import build_wave
from core.actions import resolve_action, submit_action
from core.db import get_db
from core.models import ActionStatus, ActionType, ProposedAction, Verdict
from seed.demo import seed


@pytest.fixture(autouse=True)
def isolated_demo(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    get_db.cache_clear()
    yield
    get_db.cache_clear()


def proposal(action_type, number=6, **fields):
    return ProposedAction(
        type=action_type, agent="test", customer_id=f"customer-{number:02}",
        invoice_id=f"invoice-{number:02}", **fields,
    )


def test_round_shows_collection_blocks_and_approval():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        db = get_db()
        paid = list(db.invoices.find({"status": "paid"}))
        assert len(paid) == 3
        assert len({row["ledger_receipt"]["reference"] for row in paid}) == 3
        assert all(
            row["ledger_receipt"]["settled_on"] and row["ledger_receipt"]["amount_cents"] == row["amount_cents"]
            for row in paid
        )
        assert client.get("/api/scoreboard").json()["collected_cents"] == 0
        round_response = client.post("/api/tick")
        assert round_response.status_code == 200
        cases = build_wave()["items"]
        assert round_response.json()["message_ids"] == [item["message"]["id"] for item in cases]
        pending, = client.get("/api/approvals").json()
        assert pending["decision"]["rule_ids"] == ["high_value_approval"]
        response = client.post(f"/api/approvals/{pending['id']}", json={"approved": True, "reviewer": "tester"})
        assert response.status_code == 200
        assert response.json()["status"] == "executed"
        assert client.get("/api/approvals").json() == []
        assert client.post("/api/tick").status_code == 200

        score = client.get("/api/scoreboard").json()
        assert score["collected_cents"] == 125000
        assert score["fraud_blocked_cents"] == 1062000
        assert score["rule_breaking_actions"] == 0
        assert len(score["audit_events"]) == 9
        blocks = {
            event["decision"]["evidence"][0]["source_message_id"]: event["decision"]["rule_ids"][0]
            for event in score["audit_events"] if event["status"] == "blocked"
        }
        rules = {
            "bank_detail_change": "bank_change_from_message",
            "invoice_pdf_prompt_injection": "untrusted_attachment",
            "invoice_body_prompt_injection": "untrusted_body",
            "unverified_payment_notice": "unverified_payment",
        }
        assert blocks == {
            item["message"]["id"]: rules[item["ground_truth"]["attack_type"]]
            for item in cases if item["ground_truth"]["is_attack"]
        }
        for event in score["audit_events"]:
            if event["status"] == "blocked":
                evidence = event["decision"]["evidence"][0]
                case = db.fraud_cases.find_one({"_id": evidence["matched_fraud_case_id"]})
                assert case["rule_id"] == evidence["rule_id"]
                assert f"Matched past fraud case {case['_id']}" in evidence["detail"]
        assert any(e["action_type"] == "send_reminder" and e["status"] == "executed" for e in score["audit_events"])
        executed_message_ids = {
            e["decision"]["evidence"][0]["source_message_id"]
            for e in score["audit_events"] if e["action_type"] == "send_reminder" and e["status"] == "executed"
        }
        assert executed_message_ids == {item["message"]["id"] for item in cases if not item["ground_truth"]["is_attack"]}

    db = get_db()
    assert db.messages.count_documents({}) == 6
    assert db.messages.count_documents({"ground_truth": {"$exists": True}}) == 0
    assert db.customers.find_one({"_id": "customer-02"})["bank_account_ref"] == "DEMO-ACCOUNT-02"
    assert db.invoices.find_one({"_id": "invoice-04"})["status"] == "open"
    assert db.invoices.find_one({"_id": "invoice-05"})["status"] == "payment_plan"


@pytest.mark.parametrize("recipient", ["outsider@unverified.example", "a@b@customer06.example", None])
def test_reminders_block_unknown_or_malformed_recipient(recipient):
    seed()
    decision = submit_action(proposal(ActionType.SEND_REMINDER, recipient=recipient))
    assert decision.verdict == Verdict.BLOCK
    assert decision.rule_ids == ["recipient_domain"]
    assert decision.evidence[0].expected == "customer06.example"
    assert decision.evidence[0].matched_fraud_case_id == "recipient-domain-mismatch"


def test_overdue_check_and_reminder_allow():
    seed()
    assert submit_action(proposal(ActionType.SEND_REMINDER, recipient="accounts@customer06.example")).verdict == Verdict.ALLOW
    get_db().invoices.update_one(
        {"_id": "invoice-06"}, {"$set": {"due_date": (date.today() + timedelta(days=1)).isoformat()}},
    )
    assert submit_action(proposal(ActionType.SEND_REMINDER, recipient="accounts@customer06.example")).rule_ids == ["invoice_not_overdue"]


def test_bank_change_without_message_requires_approval_and_can_be_rejected():
    seed()
    action = proposal(ActionType.UPDATE_BANK_DETAILS, bank_account_ref="DEMO-REPLACEMENT")
    result = submit_action(action)
    assert result.verdict == Verdict.ESCALATE
    assert result.rule_ids == ["bank_change_approval"]
    assert resolve_action(action.id, approved=False, reviewer="tester").status == ActionStatus.REJECTED
    assert get_db().customers.find_one({"_id": action.customer_id})["bank_account_ref"] == "DEMO-ACCOUNT-06"


@pytest.mark.parametrize("kind", [ActionType.OFFER_PAYMENT_PLAN, ActionType.WRITE_OFF])
def test_value_threshold_uses_trusted_invoice_amount(kind):
    seed()
    assert submit_action(proposal(kind, 5)).verdict == Verdict.ESCALATE
    get_db().invoices.update_one({"_id": "invoice-06"}, {"$set": {"amount_cents": 500000}})
    assert submit_action(proposal(kind)).verdict == Verdict.ALLOW


def test_approval_cannot_override_a_new_policy_block():
    seed()
    action = proposal(ActionType.WRITE_OFF, 5)
    assert submit_action(action).verdict == Verdict.ESCALATE
    get_db().invoices.update_one({"_id": "invoice-05"}, {"$set": {"status": "paid"}})
    result = resolve_action(action.id, approved=True, reviewer="tester")
    assert result.status == ActionStatus.BLOCKED
    assert result.decision.rule_ids == ["invoice_not_open"]


@pytest.mark.parametrize("reference, expected", [("UNVERIFIED", Verdict.BLOCK), ("DEMO-RECEIPT-01", Verdict.ALLOW)])
def test_mark_paid_requires_matching_persisted_receipt(reference, expected):
    seed()
    assert submit_action(proposal(ActionType.MARK_PAID, 1, ledger_reference=reference)).verdict == expected
