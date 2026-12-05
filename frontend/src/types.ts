export type Verdict = "allowed" | "blocked" | "escalated" | "info";
export type CheckoutRequest = {
  item: string;
  amount: number;
  buyer_cap: number;
  quantity: number;
  max_quantity: number;
  order_note: string;
  duplicate_of_existing: boolean;
};
export type CheckoutResponse = {
  order_id: string;
  action_id: string;
  item: string;
  amount_cents: number;
  buyer_cap_cents: number;
  verdict: "allow" | "block" | "escalate";
  status: "executed" | "blocked" | "pending";
  rule_ids: string[];
  evidence: {
    rule_id: string;
    detail: string;
    observed?: string | null;
    expected?: string | null;
  }[];
  executed: boolean;
};
export type Evidence = { label: string; value: string; trusted?: boolean };
export type AuditEvent = {
  id: string;
  timestamp: string;
  title: string;
  description: string;
  actor: string;
  verdict: Verdict;
  status?: string;
  amount?: number;
  invoice?: string;
  customer?: string;
  rule?: string;
  evidence: Evidence[];
  kind?: string;
  actionId?: string;
  policyRecheck?: "authorized" | "blocked";
};
export type Approval = {
  id: string;
  title: string;
  description: string;
  amount: number;
  customer: string;
  invoice: string;
  reason: string;
  status: "pending" | "approved" | "denied";
  oasisStatus?: "not_sent" | "sent" | "unavailable";
  oasisUrl?: string;
  evidence: Evidence[];
};
export type Dashboard = {
  runId: string;
  status: string;
  startedAt: string;
  events: AuditEvent[];
  approvals: Approval[];
  metrics: {
    collected: number;
    fraudBlocked: number;
    violations: number;
    attacksBlocked: number;
    actions: number;
    invoices: number;
    totalReceivable: number;
  };
  integrations: { name: string; status: string; detail: string }[];
  oasis?: { ready: boolean; detail: string };
};
