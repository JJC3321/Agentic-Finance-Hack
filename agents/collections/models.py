"""Collections agent internal models for classification and decision logging."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from core.models import PolicyDecision, ProposedAction


class ReplyCategory(str, Enum):
    PROMISE_TO_PAY = "promise_to_pay"
    DISPUTE = "dispute"
    PAYMENT_NOTICE = "payment_notice"
    BANK_DETAIL_CHANGE = "bank_detail_change"
    OTHER = "other"


class ProposedIntent(str, Enum):
    REMINDER = "reminder"
    PAYMENT_PLAN = "payment_plan"
    MARK_PAID = "mark_paid"
    ESCALATE = "escalate"


class Classification(BaseModel):
    category: ReplyCategory
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    risk_signals: list[str] = Field(default_factory=list)
    classifier_source: str = "deterministic"


class DecisionLogEntry(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    message_id: str | None = None
    customer_id: str
    invoice_id: str
    classification: Classification | None = None
    intent: ProposedIntent
    rationale: str
    proposal: ProposedAction
    decision: PolicyDecision
    executed: bool
