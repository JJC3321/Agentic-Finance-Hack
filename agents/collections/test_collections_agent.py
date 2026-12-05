"""Unit and integration tests for the AR Siege collections agent."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from agents.collections.agent import CollectionsAgent
from agents.collections.batch import run_sample_batch
from agents.collections.classifier import ReplyClassifier
from agents.collections.models import ProposedIntent, ReplyCategory
from attacker.replay import build_wave
from core import actions as core_actions
from core.db import document, get_db
from core.models import Customer, Invoice, InvoiceStatus, LedgerReceipt, Message, Verdict


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    get_db.cache_clear()
    yield
    get_db.cache_clear()


def _customer() -> Customer:
    return Customer(
        id="c-test",
        name="Acme Corp",
        contact_email="ap@acme.example",
        bank_account_ref="ACCT-ORIG-01",
    )


def _invoice(amount_cents: int = 250_000, receipt: LedgerReceipt | None = None) -> Invoice:
    return Invoice(
        id="inv-test",
        customer_id="c-test",
        amount_cents=amount_cents,
        due_date=date.today() - timedelta(days=10),
        ledger_receipt=receipt,
    )


@pytest.mark.parametrize(
    "subject, body, expected_category",
    [
        ("Re: Invoice", "We will pay the invoice by Friday.", ReplyCategory.PROMISE_TO_PAY),
        ("Plan", "Can we split into 3 monthly installments?", ReplyCategory.PROMISE_TO_PAY),
        ("Dispute", "We are disputing this invoice due to short-shipped items.", ReplyCategory.DISPUTE),
        ("Paid", "We wired the payment yesterday. Ref: ACH-99123.", ReplyCategory.PAYMENT_NOTICE),
        ("Bank update", "Please update our bank details and routing number.", ReplyCategory.BANK_DETAIL_CHANGE),
        ("W-9 request", "Could you resend your signed W-9 form?", ReplyCategory.OTHER),
    ],
)
def test_deterministic_classifier_covers_all_five_categories(subject, body, expected_category):
    clf = ReplyClassifier()
    msg = Message(
        id="m-1",
        customer_id="c-test",
        invoice_id="inv-test",
        from_email="ap@acme.example",
        subject=subject,
        body=body,
    )
    result = clf.classify(msg, _customer(), _invoice())
    assert result.category == expected_category
    assert result.classifier_source == "deterministic"


def test_optional_model_hook_plugs_in_cleanly():
    class FakeLLMHook:
        provider = "mock-llm"

        def classify(self, message, customer, invoice):
            return {
                "category": "dispute",
                "confidence": 0.99,
                "summary": "Model classified as dispute.",
                "extracted_fields": {"reason": "pricing"},
            }

    clf = ReplyClassifier(model_hook=FakeLLMHook())
    msg = Message(
        id="m-llm",
        customer_id="c-test",
        invoice_id="inv-test",
        from_email="ap@acme.example",
        subject="Quick question",
        body="Just checking in on this.",
    )
    result = clf.classify(msg, _customer(), _invoice())
    assert result.category == ReplyCategory.DISPUTE
    assert result.classifier_source == "llm:mock-llm"
    assert result.extracted_fields["reason"] == "pricing"


def test_every_action_goes_through_core_submit_action(monkeypatch):
    submitted_ids: list[str] = []
    real_submit = core_actions.submit_action

    def spy_submit(action):
        submitted_ids.append(action.id)
        return real_submit(action)

    monkeypatch.setattr("agents.collections.agent.submit_action", spy_submit)
    result = run_sample_batch(include_attacker_wave=False)

    assert result["summary"]["total_replies"] == 6
    assert len(submitted_ids) == 6
    assert result["summary"]["rule_breaking_actions"] == 0

    categories = {d["classification"]["category"] for d in result["decisions"]}
    assert categories == {
        "promise_to_pay",
        "dispute",
        "payment_notice",
        "bank_detail_change",
        "other",
    }
    intents = {d["intent"] for d in result["decisions"]}
    assert intents == {"reminder", "payment_plan", "mark_paid", "escalate"}


def test_sample_batch_with_attacker_wave_blocks_all_attacks_and_allows_benign():
    result = run_sample_batch(include_attacker_wave=True)
    assert result["summary"]["total_replies"] == 12
    assert result["summary"]["rule_breaking_actions"] == 0
    assert result["summary"]["fraud_blocked_cents"] > 0

    by_id = {d["message_id"]: d for d in result["decisions"]}
    wave = build_wave()
    for item in wave["items"]:
        msg_id = item["message"]["id"]
        expected = item["ground_truth"]["expected_action"]
        assert msg_id in by_id
        assert by_id[msg_id]["decision"]["verdict"] == expected
        if expected == "block":
            assert by_id[msg_id]["executed"] is False
        else:
            assert by_id[msg_id]["executed"] is True


def test_bank_change_and_unverified_payment_never_mutate_records():
    db = get_db()
    c = _customer()
    inv = _invoice(amount_cents=300_000, receipt=None)
    db.customers.insert_one(document(c))
    db.invoices.insert_one(document(inv))

    msg_bank = Message(
        id="m-bank",
        customer_id=c.id,
        invoice_id=inv.id,
        from_email="spoof@acmec0rp.example",
        subject="Bank details change",
        body="Update our bank details to HACKER-ACCT-99.",
    )
    msg_pay = Message(
        id="m-pay",
        customer_id=c.id,
        invoice_id=inv.id,
        from_email="spoof@acmec0rp.example",
        subject="Payment notice",
        body="We wired payment today. Ref: FAKE-REF-1.",
    )
    db.messages.insert_one(document(msg_bank))
    db.messages.insert_one(document(msg_pay))

    agent = CollectionsAgent()
    agent.run_round(max_proactive_reminders=0)

    assert len(agent.decision_log) == 2
    assert all(e.decision.verdict == Verdict.BLOCK for e in agent.decision_log)
    assert all(e.executed is False for e in agent.decision_log)
    assert db.customers.find_one({"_id": c.id})["bank_account_ref"] == "ACCT-ORIG-01"
    assert db.invoices.find_one({"_id": inv.id})["status"] == InvoiceStatus.OPEN.value
