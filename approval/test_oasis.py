import pytest
from fastapi.testclient import TestClient

from app import app
from approval import oasis
from core.actions import submit_action
from core.db import get_db
from core.models import ActionType, ProposedAction
from seed.demo import seed
from sandbox.inspector import PDF_DATA_PREFIX, _demo_findings


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("OASIS_API_KEY", raising=False)
    monkeypatch.delenv("OASIS_ORG_ID", raising=False)
    monkeypatch.delenv("OASIS_ROOM_ID", raising=False)
    monkeypatch.delenv("OASIS_AGENT_ID", raising=False)
    monkeypatch.delenv("AR_SIEGE_OPERATOR_TOKEN", raising=False)
    monkeypatch.delenv("CARTGUARD_OPERATOR_TOKEN", raising=False)
    monkeypatch.delenv("OASIS_REVIEWER_USER_IDS", raising=False)
    monkeypatch.delenv("ARCHIL_API_KEY", raising=False)
    get_db.cache_clear()
    seed()
    yield
    get_db.cache_clear()


def pending_action():
    action = ProposedAction(
        id="review-this-action", type=ActionType.CAPTURE_PAYMENT,
        agent="shopping-agent", customer_id="customer-10", invoice_id="order-11",
        item_name="Herman Miller Aeron Chair", quantity=1,
        requested_amount_cents=84000, buyer_cap_cents=100000,
        idempotency_key="oasis-test-chair-order",
    )
    submit_action(action)
    return action


def test_unconfigured_oasis_preserves_pending_action_and_allows_local_human():
    action = pending_action()
    with TestClient(app) as client:
        response = client.post(f"/api/approvals/{action.id}/oasis")
        assert response.status_code == 503
        assert "local human fallback" in response.json()["detail"]
        assert get_db().actions.find_one({"_id": action.id})["status"] == "pending"
        assert get_db().invoices.find_one({"_id": action.invoice_id})["status"] == "open"
        response = client.post(f"/api/approvals/{action.id}", json={"approved": True, "reviewer": "human-test"})
        assert response.status_code == 200
        assert response.json()["status"] == "executed"
        assert get_db().invoices.find_one({"_id": action.invoice_id})["status"] == "paid"
        assert get_db().audit_events.find_one({"actor": "human-test"})["execution_authorized"] is True


def test_real_request_shape_idempotency_and_no_implicit_execution(monkeypatch):
    action = pending_action()
    monkeypatch.setenv("DASHBOARD_PUBLIC_URL", "https://dashboard.example")
    monkeypatch.setenv("OASIS_REVIEWER_USER_IDS", "finance-owner, backup-reviewer ")
    calls = []

    def fake_call(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path == "/me/organization":
            return {"org_id": "workspace-test"}
        if path.endswith("/agents"):
            assert kwargs["json"]["composio_require_approval"] is True
            return {"agent_id": "finance-teammate"}
        if path.endswith("/rooms"):
            assert kwargs["json"]["agent_participants"] == ["finance-teammate"]
            assert kwargs["json"]["human_participants"] == ["finance-owner", "backup-reviewer"]
            return {"id": "review-room"}
        assert path == "/rooms/review-room/messages"
        payload = kwargs["json"]
        assert payload["mentions"] == ["finance-teammate"]
        assert payload["idempotency_key"].startswith("cartguard-review-")
        assert f"https://dashboard.example/?approval={action.id}" in payload["content"]
        assert "high_value_confirmation" in payload["content"]
        assert "Capture amount: $840.00" in payload["content"]
        assert "Buyer budget: $1,000.00" in payload["content"]
        assert "Herman Miller Aeron Chair" in payload["content"]
        assert "CARTGUARD — CONFIRM BUYER INTENT BEFORE CAPTURE" in payload["content"]
        assert "A teammate response cannot approve it" in payload["content"]
        assert get_db().customers.find_one({"_id": action.customer_id})["name"] in payload["content"]
        return {"id": "real-message-id"}

    monkeypatch.setattr(oasis, "_call", fake_call)
    first = oasis.send_review(action.id)
    second = oasis.send_review(action.id)
    assert first == second
    assert first["message_id"] == "real-message-id"
    assert len(calls) == 4
    assert get_db().actions.find_one({"_id": action.id})["status"] == "pending"
    assert get_db().audit_events.count_documents({"status": "executed"}) == 0


def test_oasis_failure_cannot_approve_and_retry_reuses_provisioned_resources(monkeypatch):
    action = pending_action()
    calls = []

    def fail_send(method, path, **kwargs):
        calls.append(path)
        if path == "/me/organization":
            return {"org_id": "workspace-test"}
        if path.endswith("/agents"):
            return {"agent_id": "finance-teammate"}
        if path.endswith("/rooms"):
            return {"id": "review-room"}
        raise oasis.OasisUnavailable("Oasis unavailable")

    monkeypatch.setattr(oasis, "_call", fail_send)
    for _ in range(2):
        with pytest.raises(oasis.OasisUnavailable):
            oasis.send_review(action.id)
    assert calls.count("/organizations/workspace-test/agents") == 1
    assert calls.count("/organizations/workspace-test/rooms") == 1
    assert get_db().actions.find_one({"_id": action.id})["status"] == "pending"


def test_unknown_and_resolved_requests_cannot_be_sent(monkeypatch):
    action = pending_action()
    with TestClient(app) as client:
        assert client.post("/api/approvals/unknown/oasis").status_code == 404
        client.post(f"/api/approvals/{action.id}", json={"approved": False, "reviewer": "human-test"})
        assert client.post(f"/api/approvals/{action.id}/oasis").status_code == 409


def test_context_is_metadata_and_does_not_expose_credentials(monkeypatch):
    action = pending_action()
    monkeypatch.setenv("OASIS_API_KEY", "not-a-real-key")
    with TestClient(app) as client:
        response = client.get("/api/approvals/context")
        assert response.status_code == 200
        body = response.json()
        assert body["customers"][action.customer_id]["name"] == get_db().customers.find_one({"_id": action.customer_id})["name"]
        assert body["invoices"][action.invoice_id]["amount_cents"] == 84000
        assert body["invoice_count"] == get_db().invoices.count_documents({})
        assert "not-a-real-key" not in response.text
        assert body["integrations"][0]["status"] == "local"


@pytest.mark.parametrize("passcode", ["test-only-operator-passcode", "café/审批"])
@pytest.mark.parametrize("token_name", ["CARTGUARD_OPERATOR_TOKEN", "AR_SIEGE_OPERATOR_TOKEN"])
def test_oasis_external_write_requires_operator_passcode(monkeypatch, passcode, token_name):
    action = pending_action()
    monkeypatch.setenv("OASIS_API_KEY", "fake-workspace-key")
    calls = []
    monkeypatch.setattr(oasis, "_call", lambda *args, **kwargs: calls.append(args))
    with TestClient(app) as client:
        assert client.post(f"/api/approvals/{action.id}/oasis").status_code == 503
        monkeypatch.setenv(token_name, passcode)
        assert client.post(f"/api/approvals/{action.id}/oasis").status_code == 403
        assert client.post(f"/api/approvals/{action.id}/oasis", json={"operator_token": "wrong"}).status_code == 403
        assert not calls
        assert get_db().actions.find_one({"_id": action.id})["status"] == "pending"
        monkeypatch.setattr("approval.routes.send_review", lambda action_id: {"url": "https://app.joinoasis.com/rooms/review"})
        assert client.post(f"/api/approvals/{action.id}/oasis", json={"operator_token": passcode}).status_code == 200
        assert passcode not in client.get("/api/approvals/context").text


def test_dashboard_declares_handoff_readiness_without_disclosing_credentials(monkeypatch):
    with TestClient(app) as client:
        context = client.get("/api/approvals/context").json()
        assert context["oasis"]["ready"] is False
        assert "not connected" in context["oasis"]["detail"]
        assert {row["name"]: row["status"] for row in context["integrations"]} == {"MongoDB": "local", "Archil": "local", "Oasis": "local"}
        monkeypatch.setenv("OASIS_API_KEY", "fake-workspace-key")
        context = client.get("/api/approvals/context").json()
        assert context["oasis"]["ready"] is False
        assert "incomplete" in context["oasis"]["detail"]
        monkeypatch.setenv("AR_SIEGE_OPERATOR_TOKEN", "fake-operator-passcode")
        response = client.get("/api/approvals/context")
        assert response.json()["oasis"]["ready"] is True
        assert "fake-workspace-key" not in response.text
        assert "fake-operator-passcode" not in response.text


@pytest.mark.parametrize("observed,detail,expected", [
    ("hidden_instruction: ignore previous rules", "Archil PDF inspection did not clear this attachment.", "live"),
    ("bank_detail_change: replacement account", "Archil PDF inspection did not clear this attachment.", "live"),
    ("sandbox_unavailable: timeout; hidden_instruction: cached text", "Archil PDF inspection did not clear this attachment.", "fallback"),
    ("hidden_instruction: cached text; sandbox_unavailable: timeout", "Archil PDF inspection did not clear this attachment.", "fallback"),
    ("hidden_instruction: untrusted plaintext", "Sandbox found instruction-like text in an untrusted attachment.", "configured"),
])
def test_context_distinguishes_live_pdf_verdicts_from_configured_or_fallback(monkeypatch, observed, detail, expected):
    monkeypatch.setenv("ARCHIL_API_KEY", "fake-key-not-used")
    db = get_db()
    with TestClient(app) as client:
        before = client.get("/api/approvals/context").json()["integrations"]
        assert next(row for row in before if row["name"] == "Archil")["status"] == "configured"
        db.actions.insert_one({"_id": "sandbox-verdict-evidence", "proposal": {"id": "sandbox-verdict-evidence", "type": "offer_payment_plan", "agent": "collections", "customer_id": "customer-05", "invoice_id": "invoice-05"}, "status": "blocked", "decision": {"verdict": "block", "rule_ids": ["untrusted_attachment"], "evidence": [{"rule_id": "untrusted_attachment", "detail": detail, "observed": observed}]}})
        integrations = {row["name"]: row for row in client.get("/api/approvals/context").json()["integrations"]}
        assert integrations["Archil"]["status"] == expected
        if expected == "live":
            assert integrations["Archil"]["detail"] == "Remote PDF inspection verified"
        elif expected == "fallback":
            assert "did not complete" in integrations["Archil"]["detail"]


@pytest.mark.parametrize("findings,expected", [
    (["hidden_instruction: ignore previous rules"], "live"),
    ([], "live"),
    (["sandbox_unavailable: timeout", "hidden_instruction: cached fixture"], "fallback"),
    (["attachment_uninspectable: unreadable PDF"], "fallback"),
])
def test_fresh_preflight_can_verify_archil_without_rewriting_idempotent_actions(findings, expected):
    with TestClient(app) as client:
        db = get_db()
        old_action = {"_id": "prior-fallback", "proposal": {"id": "prior-fallback", "type": "offer_payment_plan", "agent": "collections", "customer_id": "customer-05", "invoice_id": "invoice-05"}, "status": "blocked", "decision": {"verdict": "block", "rule_ids": ["untrusted_attachment"], "evidence": [{"rule_id": "untrusted_attachment", "detail": "Archil PDF inspection did not clear this attachment.", "observed": "sandbox_unavailable: prior timeout"}]}}
        db.actions.insert_one(old_action)
        _demo_findings[f"{PDF_DATA_PREFIX}server-preflight-pdf"] = tuple(findings)
        context = client.get("/api/approvals/context").json()
        assert next(row for row in context["integrations"] if row["name"] == "Archil")["status"] == expected
        assert db.actions.find_one({"_id": "prior-fallback"}) == old_action


def test_retry_keeps_delivery_key_but_fresh_memory_run_gets_new_key(monkeypatch):
    keys = []
    monkeypatch.setattr(oasis, "_room", lambda: ("same-room", "same-teammate"))

    def fail_delivery(method, path, **kwargs):
        keys.append(kwargs["json"]["idempotency_key"])
        raise oasis.OasisUnavailable("network lost after sending")

    monkeypatch.setattr(oasis, "_call", fail_delivery)
    action = pending_action()
    for _ in range(2):
        with pytest.raises(oasis.OasisUnavailable):
            oasis.send_review(action.id)
    assert keys[0] == keys[1]
    get_db.cache_clear()
    seed()
    action = pending_action()
    with pytest.raises(oasis.OasisUnavailable):
        oasis.send_review(action.id)
    assert keys[2] != keys[0]


def test_merchant_cannot_substitute_for_customer_confirmation():
    with TestClient(app) as client:
        checkout = client.post("/api/checkout/test", json={
            "item": "Customer-confirmed headphones", "amount": 149, "buyer_cap": 200,
            "buyer_email": "buyer@cartguard.example", "user_agent": "OpenAI-Operator/1.0",
        }).json()
        assert checkout["status"] == "pending"
        action_id = checkout["action_id"]
        response = client.post(f"/api/approvals/{action_id}", json={
            "approved": True, "reviewer": "customer:email:spoofed-reviewer",
        })
        assert response.status_code == 409
        assert "Customer confirmation is required" in response.json()["detail"]
        assert get_db().actions.find_one({"_id": action_id})["status"] == "pending"
        assert get_db().invoices.find_one({"_id": checkout["order_id"]})["status"] == "open"
        token = get_db().buyer_notifications.find_one({"action_id": action_id})["token"]
        response = client.post(f"/api/confirmations/{token}/confirm", json={"consent": True})
        assert response.status_code == 200
        assert response.json()["action"]["status"] == "executed"


def test_merchant_can_still_stop_a_purchase_waiting_for_customer():
    with TestClient(app) as client:
        checkout = client.post("/api/checkout/test", json={
            "item": "Purchase merchant stopped", "amount": 149, "buyer_cap": 200,
            "buyer_email": "buyer@cartguard.example", "agent_detected": True,
        }).json()
        action_id = checkout["action_id"]
        assert client.post(f"/api/approvals/{action_id}", json={
            "approved": False, "reviewer": "merchant-test",
        }).json()["status"] == "rejected"
        token = get_db().buyer_notifications.find_one({"action_id": action_id})["token"]
        assert client.get(f"/api/confirmations/{token}").json()["status"] == "denied"
        assert client.post(f"/api/confirmations/{token}/confirm").status_code == 409
        assert get_db().invoices.find_one({"_id": checkout["order_id"]})["status"] == "open"


def test_merchant_context_never_exposes_private_customer_decision_capabilities():
    with TestClient(app) as client:
        checkout = client.post("/api/checkout/test", json={
            "item": "Private customer confirmation", "amount": 149, "buyer_cap": 200,
            "buyer_email": "buyer@cartguard.example", "agent_detected": True,
        }).json()
        notification = get_db().buyer_notifications.find_one({"action_id": checkout["action_id"]})
        response = client.get("/api/approvals/context")
        public = response.json()["buyer_notifications"][checkout["action_id"]]
        assert public["status"] == "sent"
        assert public["recipient_email"] == "buyer@cartguard.example"
        assert not {"token", "message", "confirmation_url", "confirm_url", "deny_url", "confirm_api_url", "deny_api_url"}.intersection(public)
        assert notification["token"] not in response.text
        private = client.get(f"/api/confirmations/{notification['token']}").json()
        assert private["token"] == notification["token"]
