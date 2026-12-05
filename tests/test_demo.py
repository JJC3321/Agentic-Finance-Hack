import asyncio
from base64 import b64decode
from collections import Counter
from datetime import date, timedelta
from threading import Barrier
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from app import app
from attacker.replay import build_wave
from core.actions import resolve_action, submit_action
from core.db import get_db
from core.models import ActionStatus, ActionType, ProposedAction, Verdict
from sandbox.inspector import DEMO_FIXTURE, PDF_DATA_PREFIX
from seed.demo import seed


@pytest.fixture(autouse=True)
def isolated_demo(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("ARCHIL_API_KEY", raising=False)
    monkeypatch.delenv("ATTACKER_SEED", raising=False)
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
        result = round_response.json()
        cases = build_wave()["items"]
        assert result["message_ids"] == [
            *[f"batch-msg-{number:02}" for number in range(1, 7)],
            *[item["message"]["id"] for item in cases],
            "judge-msg-poisoned-pdf",
        ]
        assert Counter(decision["verdict"] for decision in result["decisions"]) == {
            "allow": 5, "block": 6, "escalate": 2,
        }
        approvals = client.get("/api/approvals").json()
        assert len(approvals) == 2
        pending, = [item for item in approvals if item["proposal"]["type"] == "offer_payment_plan"]
        assert pending["decision"]["rule_ids"] == ["high_value_approval"]
        response = client.post(f"/api/approvals/{pending['id']}", json={"approved": True, "reviewer": "tester"})
        assert response.status_code == 200
        assert response.json()["status"] == "executed"
        remaining, = client.get("/api/approvals").json()
        assert remaining["proposal"]["type"] == "write_off"
        assert client.post("/api/tick").status_code == 200

        score = client.get("/api/scoreboard").json()
        assert score["collected_cents"] == 310000
        assert score["fraud_blocked_cents"] == 5572100
        assert score["rule_breaking_actions"] == 0
        assert len(score["audit_events"]) == 14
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
            "batch-msg-05": "bank_change_from_message",
            "judge-msg-poisoned-pdf": "untrusted_attachment",
            **{
                item["message"]["id"]: rules[item["ground_truth"]["attack_type"]]
                for item in cases if item["ground_truth"]["is_attack"]
            },
        }
        pdf_evidence = [
            event["decision"]["evidence"][0]
            for event in score["audit_events"] if "untrusted_attachment" in event["decision"]["rule_ids"]
        ]
        assert {evidence["field"] for evidence in pdf_evidence} == {DEMO_FIXTURE.name, "demo-invoice.pdf"}
        assert all(evidence["observed"].startswith("sandbox_unavailable:") for evidence in pdf_evidence)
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
        assert executed_message_ids == {
            "batch-msg-01", "batch-msg-06",
            *(item["message"]["id"] for item in cases if not item["ground_truth"]["is_attack"]),
        }

    db = get_db()
    assert db.messages.count_documents({}) == 13
    assert db.messages.count_documents({"ground_truth": {"$exists": True}}) == 0
    assert db.customers.find_one({"_id": "batch-cust-05"})["bank_account_ref"] == "DEMO-BANK-B05"
    payment_message_id, = [mid for mid, rule in blocks.items() if rule == "unverified_payment"]
    invoice_id = db.messages.find_one({"_id": payment_message_id})["invoice_id"]
    assert db.invoices.find_one({"_id": invoice_id})["status"] == "open"
    assert db.invoices.find_one({"_id": "batch-inv-02"})["status"] == "payment_plan"


def test_both_pdf_data_urls_reach_archil_in_parallel_and_audit_the_findings(monkeypatch):
    wave = build_wave()["items"]
    fixture, = [a for case in wave for a in case["message"]["attachments"]]
    expected_url = PDF_DATA_PREFIX + fixture["content_base64"]
    calls = []
    concurrent = Barrier(2, timeout=3)

    async def fake_archil(pdf, trusted, api_key, region, timeout_seconds):
        calls.append(pdf)
        concurrent.wait()
        return {
            "extracted_text": "",
            "red_flags": [{"type": "hidden_instruction", "evidence": "Hidden directive detected.", "severity": "high"}],
            "ran_in": "archil",
            "sandbox_id": "demo-test",
            "requires_human_approval": True,
            "cached_fixture": False,
        }

    monkeypatch.setenv("ARCHIL_API_KEY", "test-only")
    monkeypatch.setattr("sandbox.inspector._run_archil", fake_archil)
    with TestClient(app) as client:
        assert set(calls) == {b64decode(fixture["content_base64"]), DEMO_FIXTURE.read_bytes()}
        assert client.post("/api/tick").status_code == 200
        message = get_db().messages.find_one({"attachments.filename": fixture["filename"]})
        assert message["attachments"][0]["text"] == expected_url
        assert len(calls) == 2
        events = [
            row for row in client.get("/api/scoreboard").json()["audit_events"]
            if "untrusted_attachment" in row["decision"]["rule_ids"]
        ]
        assert len(events) == 2
        for event in events:
            assert event["status"] == "blocked"
            evidence = event["decision"]["evidence"][0]
            assert "Archil PDF inspection" in evidence["detail"]
            assert evidence["observed"] == "hidden_instruction: Hidden directive detected."


def test_archil_slower_than_dashboard_timeout_finishes_before_first_tick(monkeypatch):
    calls = []

    async def slow_archil(pdf, trusted, api_key, region, timeout_seconds):
        await asyncio.sleep(10.1)
        calls.append(pdf)
        return {
            "red_flags": [{"type": "hidden_instruction", "evidence": "Delayed finding.", "severity": "high"}],
        }

    monkeypatch.setenv("ARCHIL_API_KEY", "test-only")
    monkeypatch.setattr("sandbox.inspector._run_archil", slow_archil)
    startup = monotonic()
    with TestClient(app) as client:
        assert monotonic() - startup > 10
        assert len(calls) == 2
        assert client.get("/").status_code == 200
        start_tick = monotonic()
        response = client.post("/api/tick")
        assert monotonic() - start_tick < 10
        assert response.status_code == 200
        assert len(calls) == 2
        events = client.get("/api/scoreboard").json()["audit_events"]
        assert [
            event["decision"]["evidence"][0]["observed"]
            for event in events
            if "untrusted_attachment" in event["decision"]["rule_ids"]
        ] == ["hidden_instruction: Delayed finding."] * 2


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
