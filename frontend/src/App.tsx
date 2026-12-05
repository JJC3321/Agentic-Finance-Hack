import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Bell,
  Check,
  CheckCheck,
  ChevronDown,
  CircleDollarSign,
  Clock3,
  Database,
  Download,
  ExternalLink,
  FileCheck2,
  Fingerprint,
  Globe2,
  Hexagon,
  LayoutDashboard,
  LockKeyhole,
  Maximize2,
  Minimize2,
  MoreHorizontal,
  Pause,
  Play,
  Radio,
  RefreshCw,
  Search,
  Shield,
  ShieldCheck,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Approval, CheckoutRequest, Dashboard, Verdict } from "./types";
import { createDemo, demoLiveEvents } from "./demo";
import { emptyDashboard, loadDashboard, request, testCheckout } from "./api";
import CheckoutLab from "./CheckoutLab";
import type { CheckoutOutcome } from "./CheckoutLab";
import { ConfirmationNotice } from "./BuyerConfirmation";

const money = (n: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(n);
const clock = (date: string) =>
  new Date(date).toLocaleTimeString("en-US", { hour12: false });
const labels: Record<Verdict, string> = {
  allowed: "Allowed",
  blocked: "Blocked",
  escalated: "Needs review",
  info: "Analyzed",
};
const icons: Record<Verdict, LucideIcon> = {
  allowed: Check,
  blocked: Shield,
  escalated: Clock3,
  info: FileCheck2,
};
const demoRequested = new URLSearchParams(location.search).get("demo") === "1";

function Badge({ verdict }: { verdict: Verdict }) {
  const Icon = icons[verdict];
  return (
    <span className={`badge ${verdict}`}>
      <Icon size={12} />
      {labels[verdict]}
    </span>
  );
}
function Metric({
  label,
  value,
  icon: Icon,
  color,
  children,
}: {
  label: string;
  value: string;
  icon: LucideIcon;
  color: string;
  children: React.ReactNode;
}) {
  return (
    <section className={`metric ${color}`}>
      <div className="metric-label">
        {label}
        <span className="metric-icon">
          <Icon size={18} strokeWidth={1.8} />
        </span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-detail">{children}</div>
      <svg className="metric-spark" viewBox="0 0 160 40" aria-hidden="true">
        <path
          d={
            color === "violet"
              ? "M0 30 H160"
              : color === "amber"
                ? "M0 35 H24 V28 H57 V28 H80 V18 H112 V18 H132 V7 H160"
                : "M0 38 L16 35 28 36 42 25 56 29 72 19 86 20 105 11 120 15 140 3 160 4"
          }
        />
      </svg>
    </section>
  );
}

export default function App() {
  const [data, setData] = useState<Dashboard>(() =>
    demoRequested ? createDemo() : emptyDashboard,
  );
  const [source, setSource] = useState<
    "connecting" | "live" | "demo" | "offline"
  >(demoRequested ? "demo" : "connecting");
  const [selectedId, setSelectedId] = useState("evt-018");
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [paused, setPaused] = useState(false);
  const [projector, setProjector] = useState(false);
  const [tab, setTab] = useState("Overview");
  const [approvalOpen, setApprovalOpen] = useState(
    new URLSearchParams(location.search).has("approval"),
  );
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [operatorToken, setOperatorToken] = useState("");
  const [oasisNotice, setOasisNotice] = useState("");
  const [lastSync, setLastSync] = useState(new Date());
  const [refresh, setRefresh] = useState(0);
  const [approvalId, setApprovalId] = useState(
    new URLSearchParams(location.search).get("approval") || "",
  );
  const modalRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!approvalOpen) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    modalRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const keyHandler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) setApprovalOpen(false);
      if (event.key !== "Tab") return;
      const focusable = modalRef.current?.querySelectorAll<HTMLElement>(
        "button:not(:disabled), a[href], input, select",
      );
      if (!focusable?.length) return;
      const first = focusable[0],
        last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", keyHandler);
    return () => {
      document.removeEventListener("keydown", keyHandler);
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, [approvalOpen, busy]);

  useEffect(() => {
    if (demoRequested) return;
    const controller = new AbortController();
    let alive = true;
    const load = async () => {
      try {
        const body = await loadDashboard(controller.signal);
        if (alive && !paused) {
          setData(body);
          setSource("live");
          setLastSync(new Date());
        }
      } catch {
        if (alive) setSource("offline");
      }
    };
    void load();
    const timer = setInterval(() => void load(), 2000);
    return () => {
      alive = false;
      controller.abort();
      clearInterval(timer);
    };
  }, [paused, refresh]);

  useEffect(() => {
    if (source !== "demo" || paused) return;
    let i = 0;
    const timer = setInterval(() => {
      const event = demoLiveEvents[i++ % demoLiveEvents.length];
      setData((previous) => ({
        ...previous,
        events: [
          {
            ...event,
            id: `demo-${Date.now()}`,
            timestamp: new Date().toISOString(),
          },
          ...previous.events,
        ].slice(0, 100),
        metrics: {
          ...previous.metrics,
          actions: previous.metrics.actions + 1,
          attacksBlocked:
            previous.metrics.attacksBlocked +
            (event.verdict === "blocked" ? 1 : 0),
          fraudBlocked:
            previous.metrics.fraudBlocked +
            (event.verdict === "blocked" ? event.amount || 0 : 0),
        },
      }));
      setLastSync(new Date());
    }, 14000);
    return () => clearInterval(timer);
  }, [source, paused]);

  useEffect(() => {
    if (notice) {
      const timer = setTimeout(() => setNotice(""), 5000);
      return () => clearTimeout(timer);
    }
  }, [notice]);
  const pending = data.approvals.filter((item) => item.status === "pending");
  const approval = pending.find((item) => item.id === approvalId) || pending[0];
  const filtered = useMemo(
    () =>
      data.events.filter(
        (event) =>
          (filter === "all" || event.verdict === filter) &&
          (tab !== "Threat defense" || event.verdict === "blocked") &&
          `${event.title} ${event.description} ${event.customer} ${event.invoice} ${event.rule}`
            .toLowerCase()
            .includes(query.toLowerCase()),
      ),
    [data.events, filter, query, tab],
  );
  const selected =
    filtered.find((item) => item.id === selectedId) || filtered[0];
  const blocked = data.events.filter((item) => item.verdict === "blocked");
  const latestRecheck = data.events.find((item) => item.policyRecheck);
  const oasisReady = source === "live" && Boolean(data.oasis?.ready);
  const progress = Math.min(
    100,
    (data.metrics.collected / Math.max(1, data.metrics.totalReceivable)) * 100,
  );

  async function decide(item: Approval, decision: "approved" | "denied") {
    if (source !== "live") return;
    if (decision === "approved" && item.requiresBuyerConfirmation) {
      setError(
        "Only the customer can confirm this purchase using their confirmation link.",
      );
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await request<{ status: string }>(
        `/api/approvals/${encodeURIComponent(item.id)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            approved: decision === "approved",
            reviewer: "dashboard-human",
          }),
        },
      );
      const updated = await loadDashboard();
      setData(updated);
      const reviewed = updated.events.find(
        (event) => event.actionId === item.id && event.policyRecheck,
      );
      if (reviewed) {
        setSelectedId(reviewed.id);
        setFilter("all");
        setQuery("");
        setTab("Audit trail");
      }
      setApprovalOpen(false);
      setNotice(
        result.status === "blocked"
          ? "Human approved → policy recheck blocked execution. No change was made."
          : decision === "approved"
            ? "Human approved → policy recheck passed → execution authorized."
            : "Human denied. No action was executed.",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Decision failed");
    } finally {
      setBusy(false);
    }
  }

  async function routeOasis(item: Approval) {
    if (!oasisReady || !operatorToken) return;
    setBusy(true);
    setError("");
    setOasisNotice("");
    try {
      const result = await request<{ url: string }>(
        `/api/approvals/${encodeURIComponent(item.id)}/oasis`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ operator_token: operatorToken }),
        },
      );
      setData((previous) => ({
        ...previous,
        approvals: previous.approvals.map((a) =>
          a.id === item.id
            ? { ...a, oasisStatus: "sent", oasisUrl: result.url }
            : a,
        ),
      }));
      setNotice(
        "Review request delivered to Oasis. Waiting for a human decision.",
      );
    } catch (err) {
      setOasisNotice(
        err instanceof Error && err.message.includes("passcode")
          ? "Check your operator passcode, or use the local human decision below. Nothing has executed."
          : "Oasis is temporarily unavailable. Nothing has executed; use the local human decision below or retry.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function simulateCheckout(
    checkout: CheckoutRequest,
  ): Promise<CheckoutOutcome> {
    setBusy(true);
    try {
      const result = await testCheckout(checkout);
      setPaused(false);
      try {
        setData(await loadDashboard());
        setSource("live");
        setLastSync(new Date());
      } catch {
        setNotice(
          "Checkout recorded. Refresh the audit feed to synchronize its evidence.",
        );
      }
      return {
        actionId: result.action_id,
        verdict:
          result.verdict === "allow"
            ? "allowed"
            : result.verdict === "block"
              ? "blocked"
              : "escalated",
        purchase: `${result.item} · ${money(result.amount_cents / 100)} · ${result.order_id}.`,
        summary:
          result.status === "blocked"
            ? "Stopped before payment capture."
            : result.status === "pending"
              ? "Capture paused. Waiting for the customer's confirmation."
              : result.executed
                ? "Policy passed. Synthetic payment captured."
                : "Policy evaluated; check the audit record for capture status.",
        detection: result.agent_detection,
        notification: result.notification,
        evidence: result.evidence.flatMap((entry) => [
          { label: entry.rule_id, value: entry.detail },
          ...(entry.observed
            ? [
                {
                  label: "Observed · untrusted",
                  value: entry.observed,
                  trusted: false,
                },
              ]
            : []),
          ...(entry.expected
            ? [
                {
                  label: "Buyer authority / policy",
                  value: entry.expected,
                  trusted: true,
                },
              ]
            : []),
        ]),
      };
    } catch (err) {
      throw new Error(
        err instanceof Error &&
        err.name !== "TimeoutError" &&
        err.name !== "AbortError"
          ? err.message
          : "Result unavailable. Refresh the audit log before retrying; this request may have been recorded.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function runRound() {
    if (source === "demo") return;
    setBusy(true);
    setError("");
    try {
      await request("/api/tick", { method: "POST" });
      setData(await loadDashboard());
      setSource("live");
      setLastSync(new Date());
      setNotice("Agent round complete. Every decision is in the audit log.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not start round.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`app ${projector ? "projector" : ""}`}>
      <aside className="sidebar">
        <a className="brand" href="/" aria-label="CartGuard home">
          <span className="brand-mark">
            <ShieldCheck size={24} />
          </span>
          <span>
            CartGuard
            <span className="brand-caption">TRUST IS THE BOTTOM LINE.</span>
          </span>
        </a>
        <div className="workspace">
          <span className="workspace-icon">S</span>
          <div>
            Merchant workspace<span>Agentic commerce</span>
          </div>
          <ChevronDown size={14} />
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav>
          {[
            { name: "Overview", icon: LayoutDashboard },
            { name: "Threat defense", icon: Shield },
            { name: "Audit trail", icon: Activity },
            { name: "Approvals", icon: Fingerprint },
          ].map(({ name, icon: Icon }) => (
            <button
              key={name}
              className={`nav-item ${tab === name ? "active" : ""}`}
              onClick={() => {
                setTab(name);
                setFilter("all");
                if (name === "Approvals") setApprovalOpen(true);
              }}
            >
              <Icon size={18} />
              {name}
              {name === "Approvals" && pending.length > 0 && (
                <span className="nav-count">{pending.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="boundary">
            <span className="boundary-icon">
              <LockKeyhole size={17} />
            </span>
            <strong>Autonomy, within limits.</strong>
            <p>
              Every action gated.
              <br />
              Every decision traceable.
            </p>
            <div>
              <span className="dot green" />
              Policy firewall active
            </div>
          </div>
          <div className="profile">
            <span className="avatar">JF</span>
            <div>
              Merchant operator<span>Buyer intent first</span>
            </div>
            <MoreHorizontal size={18} />
          </div>
        </div>
      </aside>

      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{tab}</strong>
          </div>
          <div className="topbar-right">
            <span className={`connection ${source}`}>
              <span className="dot" />
              {source === "live"
                ? "Live audit stream"
                : source === "offline"
                  ? "Connection lost · Last known data"
                  : source === "connecting"
                    ? "Connecting…"
                    : "Demo simulation"}
            </span>
            <span className="top-divider" />
            <button
              className="icon-button projector-button"
              title={projector ? "Exit presentation mode" : "Presentation mode"}
              onClick={() => setProjector(!projector)}
            >
              {projector ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
            </button>
            <button
              className="icon-button notification-button"
              aria-label={`${pending.length} pending approvals`}
              onClick={() => setApprovalOpen(true)}
            >
              <Bell size={18} />
              {pending.length > 0 && <i />}
            </button>
            <span className="avatar small">JF</span>
          </div>
        </header>

        <main>
          <section className="page-heading">
            <div>
              <div className="eyebrow">
                <span className="dot green" />
                CARTGUARD · MERCHANT CONTROL CENTER
              </div>
              <h1>
                Let AI agents buy.
                <br className="mobile-break" /> Stop the mistakes<span>.</span>
              </h1>
              <p>
                Merchant Guardrail for Agentic Commerce. Confirm intent before
                capture.
              </p>
            </div>
            <div className="heading-actions">
              <button
                className="button secondary"
                title="Refresh stream"
                onClick={() => setRefresh((n) => n + 1)}
              >
                <RefreshCw size={15} />
              </button>
              <button
                className="button run-button"
                disabled={busy || source === "connecting" || source === "demo"}
                title={
                  source === "demo"
                    ? "Static preview — controls are read-only"
                    : undefined
                }
                onClick={() => void runRound()}
              >
                <Play size={13} />
                {busy ? "Running…" : "Run agent round"}
              </button>
            </div>
          </section>
          {source === "offline" && (
            <div className="offline-banner" role="status">
              The audit server is unavailable. Displayed values are the last
              known state, not a live result.{" "}
              <a href="?demo=1">
                Open labeled demo simulation
                <ArrowUpRight size={12} />
              </a>
            </div>
          )}

          <section className="run-banner">
            <div className="run-info">
              <span className="run-icon">
                <Radio size={20} />
              </span>
              <div>
                <strong>
                  {source === "demo"
                    ? "Simulated checkout protection"
                    : data.status === "running"
                      ? "Live checkout protection"
                      : `CartGuard ${data.status}`}
                  <span className="live-pill">
                    {paused
                      ? "DISPLAY PAUSED"
                      : source === "live"
                        ? "LIVE"
                        : source === "demo"
                          ? "SIMULATED"
                          : "CONNECTING"}
                  </span>
                </strong>
                <p>
                  AI shopping agents can act. Only intended purchases get
                  through.
                </p>
              </div>
            </div>
            <div className="run-right">
              <span className="run-id">{data.runId}</span>
              <button
                className="banner-button"
                onClick={() => setPaused(!paused)}
              >
                {paused ? <Play size={14} /> : <Pause size={14} />}
                {paused ? "Resume feed" : "Pause feed"}
              </button>
            </div>
          </section>

          <div className="metrics">
            <Metric
              label="Clean agent sales"
              value={money(data.metrics.collected)}
              icon={CircleDollarSign}
              color="green"
            >
              <span className="metric-status">
                <ArrowUpRight size={13} />
                Intent-verified captures
              </span>
              <span>Policy checked before payment capture</span>
            </Metric>
            <Metric
              label="Accidental orders stopped"
              value={String(data.metrics.attacksBlocked)}
              icon={ShieldCheck}
              color="amber"
            >
              <span className="metric-status">
                <Shield size={12} />
                {money(data.metrics.fraudBlocked)} protected
              </span>
              <span>before unintended payment capture</span>
            </Metric>
            <Metric
              label="Unintended captures"
              value={String(data.metrics.violations).padStart(2, "0")}
              icon={Fingerprint}
              color="violet"
            >
              <span
                className={`metric-status ${data.metrics.violations ? "danger-text" : ""}`}
              >
                <CheckCheck size={14} />
                {data.metrics.violations
                  ? "Policy violation detected"
                  : "Buyer authority intact"}
              </span>
              <span>{data.metrics.actions} actions evaluated</span>
            </Metric>
          </div>

          <section className="integration-strip" aria-label="Integration modes">
            {data.integrations.map((integration) => {
              const status =
                source === "demo"
                  ? "Simulated"
                  : source !== "live"
                    ? "Offline"
                    : integration.status === "live"
                      ? "Live sandbox"
                      : integration.status === "connected"
                        ? integration.name === "Oasis"
                          ? "Handoff delivered"
                          : "Live database"
                        : integration.name === "MongoDB"
                          ? "Local memory"
                          : integration.name === "Oasis"
                            ? data.oasis?.ready
                              ? "Ready · not yet sent"
                              : "Local approval"
                            : integration.status === "configured"
                              ? "Configured · unverified"
                              : "Quarantine fallback";
              return (
                <div
                  className={`integration-mode ${source === "live" && ["connected", "live"].includes(integration.status) ? "verified" : "fallback"}`}
                  key={integration.name}
                >
                  <span className="dot" />
                  <div>
                    <strong>
                      {integration.name} <span>{status}</span>
                    </strong>
                    <p>
                      {source === "demo"
                        ? "Simulated only; no external service is called."
                        : source === "offline"
                          ? "Live backend is unavailable; showing the last synchronized state."
                          : integration.detail}
                    </p>
                  </div>
                </div>
              );
            })}
          </section>

          {latestRecheck && (
            <section
              className={`recheck-banner ${latestRecheck.policyRecheck}`}
              aria-label="Execution-time policy recheck"
            >
              <ShieldCheck size={26} />
              <div>
                <strong>
                  {latestRecheck.policyRecheck === "authorized"
                    ? "Human approval was not the final gate."
                    : "Human approval could not override policy."}
                </strong>
                <p>
                  Human approved <ArrowRight size={14} /> Policy rechecked{" "}
                  <ArrowRight size={14} />{" "}
                  {latestRecheck.policyRecheck === "authorized"
                    ? "Execution authorized"
                    : "Execution blocked"}
                </p>
                <span>
                  {latestRecheck.customer} · {latestRecheck.invoice} ·{" "}
                  {latestRecheck.actor}
                </span>
              </div>
              <button
                className="button secondary"
                onClick={() => {
                  setSelectedId(latestRecheck.id);
                  setFilter("all");
                  setQuery("");
                  setTab("Audit trail");
                }}
              >
                Inspect recheck evidence <ArrowRight size={14} />
              </button>
            </section>
          )}

          <CheckoutLab
            enabled={source === "live" && !busy}
            demo={source === "demo"}
            events={data.events}
            notifications={data.notifications}
            onSubmit={simulateCheckout}
            onInspect={(actionId) => {
              const event = data.events.find(
                (item) => item.actionId === actionId,
              );
              if (!event) {
                setNotice(
                  "Refresh the live audit feed to load this checkout's evidence.",
                );
                setRefresh((value) => value + 1);
                return;
              }
              setSelectedId(event.id);
              setTab("Audit trail");
              setFilter("all");
              setQuery("");
              document
                .getElementById("live-audit")
                ?.scrollIntoView({ block: "start" });
            }}
            onReview={(actionId) => {
              if (!pending.some((item) => item.id === actionId)) {
                setNotice(
                  "Refresh the approval queue before reviewing this exact checkout.",
                );
                setRefresh((value) => value + 1);
                return;
              }
              setApprovalId(actionId);
              setError("");
              setOasisNotice("");
              setApprovalOpen(true);
            }}
          />

          <section className="dashboard-grid" id="live-audit">
            <div className="left-column">
              <section className="panel activity-panel">
                <div className="panel-heading">
                  <div>
                    <h2>
                      {tab === "Threat defense"
                        ? "Threat defense"
                        : tab === "Audit trail"
                          ? "Audit trail"
                          : "Live activity"}
                      <span className="count">
                        {tab === "Threat defense"
                          ? blocked.length
                          : data.events.length}
                      </span>
                    </h2>
                    <p>Every move. Every decision. Nothing hidden.</p>
                  </div>
                  <span className="stream-status">
                    <span className={`dot ${paused ? "amber" : "green"}`} />
                    {paused ? "Paused" : "Streaming"}
                  </span>
                </div>
                <div className="feed-tools">
                  <div className="filter-tabs">
                    {["all", "allowed", "blocked", "escalated"].map((value) => (
                      <button
                        key={value}
                        className={filter === value ? "selected" : ""}
                        onClick={() => setFilter(value)}
                      >
                        {value === "all"
                          ? "All events"
                          : value === "escalated"
                            ? "Needs review"
                            : labels[value as Verdict]}
                      </button>
                    ))}
                  </div>
                  <label className="search">
                    <Search size={14} />
                    <input
                      aria-label="Search audit events"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Search events"
                    />
                  </label>
                </div>
                <div className="event-list">
                  {filtered.length === 0 ? (
                    <div className="empty-state">
                      <Search size={24} />
                      <strong>No matching events</strong>
                      <span>Try another filter or search term.</span>
                      <button
                        onClick={() => {
                          setFilter("all");
                          setQuery("");
                        }}
                      >
                        Clear filters
                      </button>
                    </div>
                  ) : (
                    filtered.map((event) => {
                      const Icon = icons[event.verdict];
                      return (
                        <button
                          className={`event-row ${selected?.id === event.id ? "selected" : ""}`}
                          key={event.id}
                          onClick={() => setSelectedId(event.id)}
                        >
                          <span className={`event-symbol ${event.verdict}`}>
                            <Icon size={17} />
                          </span>
                          <span className="event-body">
                            <span className="event-title">{event.title}</span>
                            <span className="event-meta">
                              {event.customer || event.actor}
                              <span>·</span>
                              {event.invoice || event.actor}
                            </span>
                            <span className="event-actor">{event.actor}</span>
                          </span>
                          <span className="event-right">
                            <time>{clock(event.timestamp)}</time>
                            <Badge verdict={event.verdict} />
                            {event.amount !== undefined && (
                              <span className="event-amount">
                                {money(event.amount)}
                              </span>
                            )}
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
                <div className="panel-footer">
                  <span>
                    <Database size={12} />
                    {source === "demo"
                      ? "Simulated audit log · No real payment captures"
                      : "Append-only audit log"}
                  </span>
                  <span>
                    Synced{" "}
                    {lastSync.toLocaleTimeString("en-US", {
                      hour: "2-digit",
                      minute: "2-digit",
                      hour12: false,
                    })}
                  </span>
                </div>
              </section>
              <section className="guardrail-strip">
                <span className="guardrail-icon">
                  <ShieldCheck size={23} />
                </span>
                <div>
                  <strong>The model proposes. The firewall decides.</strong>
                  <p>
                    Deterministic rules run before every action — not after the
                    damage.
                  </p>
                </div>
                <span className="guardrail-pill">
                  <span className="dot green" />
                  ENFORCED
                </span>
              </section>
            </div>

            <div className="right-column">
              <section className="panel evidence-panel">
                <div className="panel-heading">
                  <div>
                    <div className="eyebrow">
                      THE EVIDENCE, NOT JUST A VERDICT
                    </div>
                    <h2>Inside the decision</h2>
                  </div>
                  <span className="evidence-icon">
                    <Fingerprint size={22} />
                  </span>
                </div>
                {selected ? (
                  <>
                    <div className="evidence-summary">
                      <Badge verdict={selected.verdict} />
                      <span className="evidence-id">
                        {selected.invoice || selected.id}
                      </span>
                      <h3>{selected.title}</h3>
                      <p>{selected.description}</p>
                    </div>
                    <div className="rule-box">
                      <LockKeyhole size={14} />
                      <div>
                        <span>POLICY ENFORCED</span>
                        <strong>
                          {selected.rule || "Deterministic policy evaluation"}
                        </strong>
                      </div>
                    </div>
                    <div className="evidence-list">
                      {selected.evidence.map((entry, index) => (
                        <div
                          className="evidence-item"
                          key={`${entry.label}-${index}`}
                        >
                          <span
                            className={`evidence-dot ${entry.trusted === false ? "untrusted" : ""}`}
                          >
                            {entry.trusted === false ? (
                              <X size={10} />
                            ) : (
                              <Check size={10} />
                            )}
                          </span>
                          <div>
                            <span>{entry.label}</span>
                            <strong
                              className={
                                entry.trusted === false ? "untrusted-text" : ""
                              }
                            >
                              {entry.value}
                            </strong>
                          </div>
                        </div>
                      ))}
                    </div>
                    <div className="evidence-result">
                      <ShieldCheck size={14} />
                      {selected.verdict === "blocked"
                        ? "Stopped before payment capture. No unintended charge."
                        : selected.verdict === "escalated"
                          ? "Capture on hold. Confirm buyer intent to continue."
                          : "Decision recorded in the audit trail."}
                    </div>
                    {source === "live" && selected.chargebackEvidenceAvailable && selected.actionId && (
                      <a
                        className="button secondary chargeback-download"
                        href={`/api/chargeback-evidence/${encodeURIComponent(selected.actionId)}`}
                      >
                        <Download size={16} />
                        Download Chargeback Evidence Packet
                      </a>
                    )}
                  </>
                ) : (
                  <div className="empty-state">
                    Waiting for the first audited action.
                  </div>
                )}
              </section>

              <section className="approval-card">
                <div className="approval-card-top">
                  <span className="oasis-mark">
                    <Globe2 size={15} />
                    oasis
                  </span>
                  <span className="approval-indicator">
                    {pending.length
                      ? `${pending.length} HUMAN DECISION`
                      : "ALL CLEAR"}
                  </span>
                </div>
                <h3>
                  {approval
                    ? "Some decisions are still yours."
                    : "You’re all caught up."}
                </h3>
                <p>
                  {approval
                    ? `${approval.customer} · ${money(approval.amount)} at stake`
                    : "No agent purchases are waiting for intent confirmation."}
                </p>
                <button
                  className="button approval-button"
                  onClick={() => setApprovalOpen(true)}
                >
                  {approval
                    ? "View customer confirmation"
                    : "View approval queue"}
                  <ArrowRight size={16} />
                </button>
                <div className="approval-note">
                  <LockKeyhole size={11} />
                  {approval
                    ? "Capture stays paused until the customer confirms."
                    : "Human control. Always available."}
                </div>
              </section>
            </div>
          </section>

          <section className="bottom-grid">
            <div className="panel collection-panel">
              <div className="collection-heading">
                <div>
                  <h2>Intended sales. Protected.</h2>
                  <p>Clean sales against the checkout volume in scope</p>
                </div>
                <strong>
                  {Math.round(progress)}
                  <span>%</span>
                </strong>
              </div>
              <div className="progress-track">
                <div style={{ width: `${progress}%` }} />
              </div>
              <div className="collection-legend">
                <span>
                  <i />
                  {money(data.metrics.collected)} clean sales
                </span>
                <span>{data.metrics.invoices} orders in scope</span>
              </div>
            </div>
            <div className="panel defense-panel">
              <span className="defense-icon">
                <ShieldCheck size={25} />
              </span>
              <div>
                <span className="eyebrow">MERCHANT PROTECTION</span>
                <h3>
                  {data.metrics.attacksBlocked} mistakes stopped.{" "}
                  {data.metrics.violations} unintended captures.
                </h3>
                <p>
                  {blocked.length
                    ? "Prevent the wrong purchase. Avoid the chargeback."
                    : "Standing watch before every agent checkout."}
                </p>
              </div>
              <ArrowUpRight size={20} />
            </div>
          </section>

          <footer className="page-footer">
            <span>
              <Hexagon size={13} />
              CartGuard<span className="footer-separator">/</span>Let AI agents
              buy. Stop the mistakes.
            </span>
            <div>
              {data.integrations.map((integration) => (
                <span
                  title={`${integration.detail} · ${integration.status}`}
                  key={integration.name}
                >
                  <i
                    className={`dot ${integration.status === "connected" || integration.status === "live" ? "green" : "neutral"}`}
                  />
                  {integration.name}
                </span>
              ))}
            </div>
          </footer>
        </main>
      </div>

      {notice && (
        <div className="toast" role="status">
          <Check size={16} />
          {notice}
          <button
            aria-label="Dismiss notification"
            onClick={() => setNotice("")}
          >
            <X size={14} />
          </button>
        </div>
      )}
      {approvalOpen && (
        <div
          className="modal-backdrop"
          onClick={() => !busy && setApprovalOpen(false)}
        >
          <section
            className="approval-modal"
            ref={modalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="approval-heading"
            onClick={(e) => e.stopPropagation()}
            onFocusCapture={(event) =>
              event.target.scrollIntoView({
                block: "nearest",
                inline: "nearest",
                behavior: "instant",
              })
            }
          >
            <div className="modal-header">
              <span className="oasis-mark">
                <Globe2 size={18} />
                oasis <span>× CARTGUARD</span>
              </span>
              <button
                className="icon-button"
                aria-label="Close approval review"
                disabled={busy}
                onClick={() => setApprovalOpen(false)}
              >
                <X size={20} />
              </button>
            </div>
            {pending.length > 1 && (
              <label className="approval-picker">
                Pending request
                <select
                  value={approval?.id || ""}
                  onChange={(event) => {
                    setApprovalId(event.target.value);
                    setError("");
                  }}
                >
                  {pending.map((item) => (
                    <option value={item.id} key={item.id}>
                      {item.customer} · {item.title}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {approval ? (
              <>
                <div className="eyebrow">
                  CONFIRM BUYER INTENT BEFORE CAPTURE
                </div>
                <h2 id="approval-heading">{approval.title}</h2>
                <p className="modal-description">{approval.description}</p>
                {approval.notification && (
                  <ConfirmationNotice notification={approval.notification} />
                )}
                <div className="approval-facts">
                  <div>
                    <span>Buyer</span>
                    <strong>{approval.customer}</strong>
                  </div>
                  <div>
                    <span>Order</span>
                    <strong>{approval.invoice}</strong>
                  </div>
                  <div>
                    <span>Capture amount</span>
                    <strong>{money(approval.amount)}</strong>
                  </div>
                </div>
                <div className="review-reason">
                  <Shield size={18} />
                  <div>
                    <strong>Why the agent stopped</strong>
                    <p>{approval.reason}</p>
                  </div>
                </div>
                <div className="modal-evidence">
                  {approval.evidence.map((entry) => (
                    <div key={entry.label}>
                      <span>{entry.label}</span>
                      <strong>{entry.value}</strong>
                    </div>
                  ))}
                </div>
                <div className="oasis-route">
                  <div>
                    <strong>
                      <Globe2 size={16} />
                      {approval.oasisStatus === "sent"
                        ? "Delivered to Oasis"
                        : oasisReady
                          ? "Route through your Oasis teammate"
                          : "Merchant review is available"}
                    </strong>
                    <p>
                      {approval.oasisStatus === "sent"
                        ? "Payment capture stays paused until the customer confirms. Oasis review cannot replace customer consent."
                        : source === "demo"
                          ? "This is a simulation. No external review or financial action will be sent."
                          : approval.requiresBuyerConfirmation
                            ? "Use Oasis for merchant context. Only the customer can authorize this purchase through their confirmation link."
                            : data.oasis?.detail ||
                              "Local human review is available once the live backend connects."}
                    </p>
                  </div>
                  {approval.oasisUrl ? (
                    <a
                      className="button secondary"
                      href={approval.oasisUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open Oasis
                      <ExternalLink size={13} />
                    </a>
                  ) : (
                    <button
                      className="button secondary"
                      disabled={
                        busy ||
                        !oasisReady ||
                        !operatorToken ||
                        approval.oasisStatus === "sent"
                      }
                      onClick={() => void routeOasis(approval)}
                    >
                      {busy
                        ? "Sending…"
                        : approval.oasisStatus === "sent"
                          ? "Sent"
                          : source === "demo"
                            ? "Simulation only"
                            : !oasisReady
                              ? "Oasis not connected"
                              : "Send to Oasis"}
                      <ArrowUpRight size={13} />
                    </button>
                  )}
                </div>
                {oasisReady && approval.oasisStatus !== "sent" && (
                  <label className="operator-passcode">
                    Oasis operator passcode
                    <input
                      type="password"
                      autoComplete="off"
                      value={operatorToken}
                      onChange={(event) => setOperatorToken(event.target.value)}
                      placeholder="Required when Oasis is configured"
                    />
                  </label>
                )}
                {oasisNotice && (
                  <div className="fallback-notice" role="status">
                    <ShieldCheck size={16} />
                    <span>{oasisNotice}</span>
                  </div>
                )}
                {error && (
                  <div className="error-box" role="alert">
                    {error}
                  </div>
                )}
                <div className="fallback-label">
                  {source === "demo"
                    ? "STATIC PREVIEW · DECISIONS ARE READ-ONLY"
                    : approval.requiresBuyerConfirmation
                      ? "CUSTOMER CONSENT REQUIRED · MERCHANT CANNOT APPROVE"
                      : "LOCAL HUMAN FALLBACK · RECORDED IN THE AUDIT LOG"}
                </div>
                <div className="decision-buttons">
                  <button
                    className="button deny-button"
                    disabled={busy || source !== "live"}
                    onClick={() => void decide(approval, "denied")}
                  >
                    <X size={16} />
                    Stop this purchase
                  </button>
                  <button
                    className="button approve-button"
                    disabled={
                      busy ||
                      source !== "live" ||
                      approval.requiresBuyerConfirmation
                    }
                    onClick={() => void decide(approval, "approved")}
                  >
                    <Check size={16} />
                    {busy
                      ? "Saving…"
                      : approval.requiresBuyerConfirmation
                        ? "Waiting for customer"
                        : "Confirm intent & approve"}
                  </button>
                </div>
                <p className="modal-footnote">
                  <LockKeyhole size={12} />
                  Only this order. CartGuard rechecks policy before capture.
                </p>
              </>
            ) : (
              <div className="empty-state">
                <ShieldCheck size={40} />
                <h2 id="approval-heading">No pending decisions</h2>
                <span>
                  Agent purchases that need buyer-intent confirmation appear
                  here.
                </span>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
