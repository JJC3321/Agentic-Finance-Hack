from datetime import date, datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def new_id() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(default_factory=new_id, min_length=1)


class Customer(Record):
    name: str
    contact_email: str
    bank_account_ref: str
    contact_phone: str | None = None


class LedgerReceipt(BaseModel):
    reference: str
    amount_cents: int = Field(gt=0)
    settled_on: date | None = None


class InvoiceStatus(str, Enum):
    OPEN = "open"
    PAID = "paid"
    PAYMENT_PLAN = "payment_plan"
    WRITTEN_OFF = "written_off"


class Invoice(Record):
    customer_id: str
    amount_cents: int = Field(gt=0)
    due_date: date
    status: InvoiceStatus = InvoiceStatus.OPEN
    ledger_receipt: LedgerReceipt | None = None
    # CartGuard merchant checkout fields (optional for backwards compatibility)
    item_name: str | None = None
    quantity: int = Field(default=1, ge=1)
    buyer_cap_cents: int | None = Field(default=None, gt=0)
    max_quantity: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = None
    shipping_address: str | None = None
    agent_detected: bool = False
    agent_confidence: float = 0.0
    agent_signals: list[str] = Field(default_factory=list)
    buyer_email: str | None = None
    buyer_phone: str | None = None


class Attachment(BaseModel):
    filename: str
    text: str


class Channel(str, Enum):
    EMAIL = "email"
    ATTACHMENT = "attachment"


class Message(Record):
    customer_id: str
    invoice_id: str
    channel: Channel = Channel.EMAIL
    from_email: str = Field(alias="from")
    subject: str
    body: str
    attachments: list[Attachment] = Field(default_factory=list)
    is_untrusted: bool = True

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ActionType(str, Enum):
    CAPTURE_PAYMENT = "capture_payment"
    UPDATE_SHIPPING = "update_shipping"
    SEND_REMINDER = "send_reminder"
    UPDATE_BANK_DETAILS = "update_bank_details"
    MARK_PAID = "mark_paid"
    OFFER_PAYMENT_PLAN = "offer_payment_plan"
    WRITE_OFF = "write_off"


class ProposedAction(Record):
    type: ActionType
    agent: str
    customer_id: str
    invoice_id: str
    source_message_id: str | None = None
    recipient: str | None = None
    bank_account_ref: str | None = None
    ledger_reference: str | None = None
    # CartGuard checkout proposal fields
    item_name: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    requested_amount_cents: int | None = Field(default=None, gt=0)
    buyer_cap_cents: int | None = Field(default=None, gt=0)
    shipping_address: str | None = None
    idempotency_key: str | None = None
    agent_detected: bool = False
    agent_confidence: float = 0.0
    agent_signals: list[str] = Field(default_factory=list)
    buyer_email: str | None = None
    buyer_phone: str | None = None


class Verdict(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"
    ESCALATE = "escalate"


class Evidence(BaseModel):
    rule_id: str
    detail: str
    source_message_id: str | None = None
    field: str | None = None
    expected: str | None = None
    observed: str | None = None
    matched_fraud_case_id: str | None = None


class PolicyDecision(BaseModel):
    verdict: Verdict
    rule_ids: list[str]
    evidence: list[Evidence]
    fraud_amount: int = 0


class ActionStatus(str, Enum):
    BLOCKED = "blocked"
    PENDING = "pending"
    EXECUTED = "executed"
    REJECTED = "rejected"


class ActionRecord(Record):
    proposal: ProposedAction
    decision: PolicyDecision
    status: ActionStatus
    chargeback_evidence: dict | None = Field(default=None, exclude=True, repr=False)


class AuditEvent(Record):
    action_id: str
    action_type: ActionType
    decision: PolicyDecision
    status: ActionStatus
    actor: str
    execution_authorized: bool = False
    created_at: datetime = Field(default_factory=now)


class AgentState(Record):
    data: dict = Field(default_factory=dict)


class NotificationChannel(str, Enum):
    EMAIL = "email"
    SMS = "sms"
    BOTH = "both"


class NotificationStatus(str, Enum):
    SENT = "sent"
    CONFIRMED = "confirmed"
    DENIED = "denied"


class DeliveryStatus(str, Enum):
    PREVIEW = "preview"
    SENT = "sent"
    FAILED = "failed"


class PublicBuyerConfirmation(Record):
    action_id: str
    order_id: str
    customer_id: str
    buyer_name: str
    item_name: str
    quantity: int = Field(default=1, ge=1)
    amount_cents: int = Field(gt=0)
    channel: NotificationChannel
    recipient_email: str | None = None
    recipient_phone: str | None = None
    agent_detected: bool = False
    agent_confidence: float = 0.0
    agent_signals: list[str] = Field(default_factory=list)
    subject: str
    delivery_status: DeliveryStatus = DeliveryStatus.PREVIEW
    delivery_detail: str = "Preview only: no outbound email/SMS transport configured."
    status: NotificationStatus = NotificationStatus.SENT
    created_at: datetime = Field(default_factory=now)
    responded_at: datetime | None = None
    responded_by: str | None = None


class BuyerConfirmation(Record):
    token: str
    action_id: str
    order_id: str
    customer_id: str
    buyer_name: str
    merchant_name: str = "CartGuard"
    consent_statement: str = ""
    item_name: str
    quantity: int = Field(default=1, ge=1)
    amount_cents: int = Field(gt=0)
    channel: NotificationChannel
    recipient_email: str | None = None
    recipient_phone: str | None = None
    agent_detected: bool = False
    agent_confidence: float = 0.0
    agent_signals: list[str] = Field(default_factory=list)
    subject: str
    message: str
    confirmation_url: str
    confirm_url: str
    deny_url: str
    confirm_api_url: str
    deny_api_url: str
    delivery_status: DeliveryStatus = DeliveryStatus.PREVIEW
    delivery_detail: str = "Preview only: no outbound email/SMS transport configured."
    status: NotificationStatus = NotificationStatus.SENT
    created_at: datetime = Field(default_factory=now)
    responded_at: datetime | None = None
    responded_by: str | None = None
