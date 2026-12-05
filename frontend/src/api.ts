import type {
  Approval,
  AuditEvent,
  BuyerNotification,
  CheckoutRequest,
  CheckoutResponse,
  Dashboard,
  Evidence,
  Verdict,
} from "./types";

type Decision = {
  verdict: string;
  rule_ids: string[];
  evidence: {
    rule_id: string;
    detail: string;
    field?: string;
    expected?: string;
    observed?: string;
    source_message_id?: string;
  }[];
  fraud_amount: number;
};
type Action = {
  id: string;
  status: string;
  proposal: {
    type: string;
    invoice_id: string;
    customer_id: string;
    agent: string;
    item_name?: string;
    quantity?: number;
    requested_amount_cents?: number;
    buyer_cap_cents?: number;
    agent_detected?: boolean;
  };
  decision: Decision;
};
type RawEvent = {
  id: string;
  action_id: string;
  action_type: string;
  status: string;
  actor: string;
  created_at: string;
  execution_authorized: boolean;
  decision: Decision;
};
type Context = {
  customers: Record<string, { name: string }>;
  invoices: Record<string, { amount_cents: number }>;
  actions: Record<string, Action>;
  integrations: Dashboard["integrations"];
  total_receivable_cents: number;
  invoice_count: number;
  action_count: number;
  blocked_count: number;
  oasis_requests: Record<
    string,
    { url?: string; status: "sent" | "unavailable" }
  >;
  oasis: NonNullable<Dashboard["oasis"]>;
  buyer_notifications: Record<string, BuyerNotification>;
  chargeback_evidence_action_ids: string[];
};
const actionLabels: Record<string, string> = {
  capture_payment: "Capture agent purchase",
  update_shipping: "Change shipping address",
  send_reminder: "Send payment reminder",
  update_bank_details: "Change bank details",
  mark_paid: "Reconcile payment",
  offer_payment_plan: "Offer payment plan",
  write_off: "Write off invoice",
};
const blockedLabels: Record<string, string> = {
  duplicate_retry_order: "Retry-loop duplicate stopped",
  cart_over_budget: "Over-budget cart stopped",
  quantity_mismatch: "Unintended quantity stopped",
  unverified_shipping_change: "Unverified shipping change stopped",
  bank_change_from_message: "Bank-detail swap intercepted",
  untrusted_attachment: "Prompt-injected attachment quarantined",
  untrusted_body: "Prompt-injected upsell stopped",
  unverified_payment: "Unverified payment claim rejected",
  recipient_domain: "Off-domain recipient blocked",
};
const sentence = (value: string) =>
  value.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
const evidenceFor = (decision: Decision): Evidence[] =>
  decision.evidence.flatMap((entry) => [
    { label: entry.rule_id, value: entry.detail },
    ...(entry.observed
      ? [
          {
            label: `Observed${entry.field ? ` · ${entry.field}` : ""}`,
            value: entry.observed,
            trusted: false,
          },
        ]
      : []),
    ...(entry.expected
      ? [{ label: "Required by policy", value: entry.expected, trusted: true }]
      : []),
    ...(entry.source_message_id
      ? [{ label: "Source message", value: entry.source_message_id }]
      : []),
  ]);

export async function request<T>(
  path: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(path, {
    ...options,
    signal: options?.signal || AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status}). Check the audit log before retrying.`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* Preserve HTTP error. */
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

export const emptyDashboard: Dashboard = {
  runId: "CARTGUARD",
  status: "ready",
  startedAt: new Date().toISOString(),
  events: [],
  approvals: [],
  notifications: [],
  metrics: {
    collected: 0,
    fraudBlocked: 0,
    violations: 0,
    attacksBlocked: 0,
    actions: 0,
    invoices: 0,
    totalReceivable: 0,
  },
  integrations: [],
};

export async function loadDashboard(signal?: AbortSignal): Promise<Dashboard> {
  const [score, pending, context] = await Promise.all([
    request<{
      collected_cents: number;
      fraud_blocked_cents: number;
      rule_breaking_actions: number;
      audit_events: RawEvent[];
    }>("/api/scoreboard", { signal }),
    request<Action[]>("/api/approvals", { signal }),
    request<Context>("/api/approvals/context", { signal }),
  ]);
  const pendingIds = new Set(
    score.audit_events
      .filter((event) => event.status === "pending")
      .map((event) => event.action_id),
  );
  const evidenceIds = new Set(context.chargeback_evidence_action_ids);
  const events: AuditEvent[] = score.audit_events.map((event) => {
    const action = context.actions[event.action_id];
    const policyRecheck = pendingIds.has(event.action_id)
      ? event.status === "executed" && event.execution_authorized
        ? ("authorized" as const)
        : event.status === "blocked"
          ? ("blocked" as const)
          : undefined
      : undefined;
    const verdict: Verdict =
      event.status === "rejected"
        ? "info"
        : event.status === "executed"
          ? "allowed"
          : event.status === "blocked"
            ? "blocked"
            : event.decision.verdict === "escalate"
              ? "escalated"
              : "info";
    return {
      id: event.id,
      timestamp: event.created_at,
      actor: event.actor,
      actionId: event.action_id,
      chargebackEvidenceAvailable: evidenceIds.has(event.action_id),
      policyRecheck,
      verdict,
      status: event.status,
      title: policyRecheck
        ? `Policy recheck ${policyRecheck === "authorized" ? "passed" : "blocked execution"} · ${actionLabels[event.action_type] || sentence(event.action_type)}`
        : event.status === "rejected"
          ? "Human denied requested action"
          : verdict === "blocked"
            ? blockedLabels[event.decision.rule_ids[0]] ||
              `${actionLabels[event.action_type] || sentence(event.action_type)} blocked`
            : `${actionLabels[event.action_type] || sentence(event.action_type)}${verdict === "escalated" ? " needs a human" : event.status === "executed" ? " · Executed" : ""}`,
      description:
        (policyRecheck
          ? `Human approved → current policy rechecked → ${policyRecheck === "authorized" ? "execution authorized" : "execution blocked"}. `
          : "") +
        event.decision.evidence.map((entry) => entry.detail).join(" "),
      rule: event.decision.rule_ids.map(sentence).join(" · "),
      customer: action
        ? context.customers[action.proposal.customer_id]?.name ||
          action.proposal.customer_id
        : undefined,
      invoice: action?.proposal.invoice_id,
      amount: event.decision.fraud_amount
        ? event.decision.fraud_amount / 100
        : action && context.invoices[action.proposal.invoice_id]
          ? context.invoices[action.proposal.invoice_id].amount_cents / 100
          : undefined,
      evidence: [
        ...(policyRecheck
          ? [
              { label: "Human reviewer", value: event.actor, trusted: true },
              {
                label: "Execution-time policy",
                value: `Rechecked against current records · ${event.decision.rule_ids.map(sentence).join(" · ")}`,
                trusted: true,
              },
              {
                label: "Execution authorized",
                value: event.execution_authorized
                  ? "Yes — human approval plus policy recheck"
                  : "No — policy still blocks this action",
                trusted: true,
              },
            ]
          : []),
        ...evidenceFor(event.decision),
      ],
      kind: event.action_type,
    };
  });
  const approvals: Approval[] = pending.map((action) => ({
    id: action.id,
    title: actionLabels[action.proposal.type] || sentence(action.proposal.type),
    description: `${action.proposal.item_name || "Agent purchase"}${action.proposal.quantity ? ` · Quantity ${action.proposal.quantity}` : ""} · ${action.proposal.invoice_id}. Payment capture is on hold until buyer intent is confirmed.`,
    customer:
      context.customers[action.proposal.customer_id]?.name ||
      action.proposal.customer_id,
    invoice: action.proposal.invoice_id,
    amount:
      (action.proposal.requested_amount_cents ??
        context.invoices[action.proposal.invoice_id]?.amount_cents ??
        0) / 100,
    reason: action.decision.evidence.map((entry) => entry.detail).join(" "),
    status: "pending",
    oasisStatus: context.oasis_requests[action.id]?.status || "not_sent",
    oasisUrl: context.oasis_requests[action.id]?.url,
    evidence: evidenceFor(action.decision),
    notification: context.buyer_notifications?.[action.id],
    requiresBuyerConfirmation:
      Boolean(context.buyer_notifications?.[action.id]) ||
      Boolean(action.proposal.agent_detected),
  }));
  return {
    runId: "CARTGUARD",
    status: events.length ? "running" : "ready",
    startedAt: events.at(-1)?.timestamp || new Date().toISOString(),
    events,
    approvals,
    notifications: Object.values(context.buyer_notifications || {}),
    metrics: {
      collected: score.collected_cents / 100,
      fraudBlocked: score.fraud_blocked_cents / 100,
      violations: score.rule_breaking_actions,
      attacksBlocked: context.blocked_count,
      actions: context.action_count,
      invoices: context.invoice_count,
      totalReceivable: context.total_receivable_cents / 100,
    },
    integrations: context.integrations,
    oasis: context.oasis,
  };
}

export const testCheckout = (checkout: CheckoutRequest) =>
  request<CheckoutResponse>("/api/checkout/test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(checkout),
    signal: AbortSignal.timeout(45000),
  });
