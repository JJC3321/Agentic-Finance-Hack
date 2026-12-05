import { useEffect, useState } from "react";
import { Check, Clock3, Mail, ShieldCheck, X } from "lucide-react";
import { request } from "./api";
import type { BuyerConfirmation, BuyerNotification } from "./types";

const money = (cents: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    cents / 100,
  );
const channelName = (channel: BuyerNotification["channel"]) =>
  channel === "both" ? "Email + SMS" : channel === "sms" ? "SMS" : "Email";
const recipients = (item: BuyerNotification) =>
  [
    item.channel !== "sms" && item.recipient_email,
    item.channel !== "email" && item.recipient_phone,
  ]
    .filter(Boolean)
    .join(" · ") || "No customer contact available";

export function ConfirmationNotice({
  notification,
}: {
  notification: BuyerNotification;
}) {
  const sent = notification.delivery_status === "sent";
  return (
    <section
      className="buyer-notification"
      aria-label="Customer confirmation notification"
    >
      <div className="buyer-notification-heading">
        <Mail size={18} />
        <strong>Customer confirmation</strong>
        <span className="notification-state">
          {notification.status === "confirmed"
            ? "Confirmed"
            : notification.status === "denied"
              ? "Stopped"
              : "Awaiting buyer"}
        </span>
      </div>
      <dl>
        <div>
          <dt>Channel</dt>
          <dd>{channelName(notification.channel)}</dd>
        </div>
        <div>
          <dt>To</dt>
          <dd>{recipients(notification)}</dd>
        </div>
      </dl>
      <p className={sent ? "delivery-sent" : "delivery-preview"}>
        {sent
          ? "Notification submitted to delivery provider"
          : notification.delivery_status === "failed"
            ? "Notification delivery failed"
            : "Notification preview · delivery not verified"}
      </p>
      {notification.delivery_detail && <p>{notification.delivery_detail}</p>}
      <p>{notification.subject}</p>
      <p className="notification-help">
        {notification.status === "sent"
          ? "Customer confirmation links stay private. The checkout contact—not the merchant or Oasis—must respond."
          : "The customer's decision and checkout policy are recorded in the audit log."}
      </p>
    </section>
  );
}

type DecisionResult = {
  confirmation: BuyerConfirmation;
  action: { status: string; decision: { evidence: { detail: string }[] } };
};

export default function CustomerConfirmation({ token }: { token: string }) {
  const demo = new URLSearchParams(location.search).get("demo") === "1";
  const [record, setRecord] = useState<BuyerConfirmation | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState("");
  const [policyBlocked, setPolicyBlocked] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (demo) {
      setLoading(false);
      setError(
        "Static preview is read-only. Open the original customer link without demo mode to review a live request.",
      );
      return;
    }
    if (!token.trim()) {
      setLoading(false);
      setError(
        "This confirmation link is incomplete. Open the complete link from your email or SMS.",
      );
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setConsent(false);
    request<BuyerConfirmation>(
      `/api/confirmations/${encodeURIComponent(token)}`,
      { signal: controller.signal },
    )
      .then(setRecord)
      .catch((err: unknown) => {
        if (!controller.signal.aborted)
          setError(
            err instanceof Error
              ? err.message
              : "This purchase could not be loaded.",
          );
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [token, demo, attempt]);

  async function decide(approved: boolean) {
    if (demo || busy || !record || record.status !== "sent" || (approved && !consent)) return;
    setBusy(true);
    setError("");
    try {
      const result = await request<DecisionResult>(
        `/api/confirmations/${encodeURIComponent(token)}/${approved ? "confirm" : "deny"}`,
        approved
          ? {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ consent }),
            }
          : { method: "POST" },
      );
      setRecord(result.confirmation);
      setPolicyBlocked(approved && result.action.status === "blocked");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Decision unavailable. Reload before trying again.",
      );
      // Reconcile a request resolved in another tab without repeating a decision.
      try {
        setRecord(
          await request<BuyerConfirmation>(
            `/api/confirmations/${encodeURIComponent(token)}`,
          ),
        );
      } catch {
        /* Keep the original error. */
      }
    } finally {
      setBusy(false);
    }
  }

  const pending = record?.status === "sent";
  return (
    <div className="customer-shell">
      <header className="customer-brand">
        <ShieldCheck size={28} />
        <strong>CartGuard</strong>
        <span>BUYER CONFIRMATION</span>
      </header>
      <main className="customer-card" aria-busy={loading || busy}>
        <div className="customer-emblem">
          <ShieldCheck size={34} />
        </div>
        {loading ? (
          <>
            <span className="eyebrow">CHECKING YOUR PURCHASE</span>
            <h1>One moment…</h1>
            <p>Loading the checkout for your review.</p>
          </>
        ) : record ? (
          <>
            <span
              className={`customer-status ${pending ? "pending" : "resolved"}`}
            >
              {pending ? (
                <Clock3 size={15} />
              ) : record.status === "confirmed" ? (
                <Check size={15} />
              ) : (
                <X size={15} />
              )}
              {pending
                ? "Payment is on hold"
                : record.status === "confirmed"
                  ? "Purchase confirmed"
                  : "Purchase stopped"}
            </span>
            <h1>
              {pending
                ? "Did you want this purchase?"
                : record.status === "confirmed"
                  ? "You're all set."
                  : "No payment was captured."}
            </h1>
            <p className="customer-intro">
              {pending
                ? `Hi ${record.buyer_name}. ${record.agent_detected ? "A shopping agent is trying to buy this using your checkout details." : "This checkout needs your confirmation before payment."}`
                : record.status === "confirmed"
                  ? "Your confirmation was recorded, the final checkout checks passed, and payment capture was authorized."
                  : policyBlocked
                    ? "You confirmed, but the final checkout checks stopped this purchase. Your approval could not override the guardrail."
                    : "This purchase has been stopped. No further action is needed."}
            </p>
            <div className="customer-purchase">
              <span>YOUR CHECKOUT</span>
              <h2>{record.item_name}</h2>
              <p>Merchant: {record.merchant_name}</p>
              <p>Quantity: {record.quantity ?? "Not provided"}</p>
              <strong>{money(record.amount_cents)}</strong>
              <p>{record.order_id}</p>
            </div>
            <dl className="customer-contact">
              <div>
                <dt>Checkout contact</dt>
                <dd>{recipients(record)}</dd>
              </div>
            </dl>
            {pending && (
              <>
                <label className="customer-consent">
                  <input
                    type="checkbox"
                    checked={consent}
                    disabled={busy || demo}
                    onChange={(event) => setConsent(event.target.checked)}
                  />
                  <span>{record.consent_statement}</span>
                </label>
                <div className="customer-decisions">
                  <button
                    className="button approve-button"
                    disabled={busy || demo || !consent}
                    onClick={() => void decide(true)}
                  >
                    <Check size={19} />
                    {busy ? "Saving your decision…" : "Yes, I want this purchase"}
                  </button>
                  <button
                    className="button deny-button"
                    disabled={busy || demo}
                    onClick={() => void decide(false)}
                  >
                    <X size={19} />
                    No, stop this purchase
                  </button>
                </div>
              </>
            )}
            <p className="customer-assurance">
              <ShieldCheck size={16} />
              {pending
                ? "Nothing is captured unless you confirm and the final checkout checks pass."
                : "Your decision applies only to this order."}
            </p>
          </>
        ) : (
          <>
            <span className="eyebrow">CUSTOMER CONFIRMATION</span>
            <h1>We couldn't open this purchase.</h1>
            <p>
              Check that you opened the complete link from your notification.
            </p>
          </>
        )}
        {error && (
          <div className="error-box" role="alert">
            {error}
          </div>
        )}
        {!loading && !demo && !busy && (
          <button
            className="customer-reload"
            onClick={() => setAttempt((value) => value + 1)}
          >
            Reload purchase status
          </button>
        )}
      </main>
      <p className="customer-footer">
        CartGuard · Let AI agents buy. Stop the mistakes.
      </p>
    </div>
  );
}
