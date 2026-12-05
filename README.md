# CartGuard

**Let AI agents buy. Stop the mistakes.**

CartGuard is a merchant-side guardrail for agentic commerce that sits between an AI shopping agent's checkout proposal and payment capture. It detects automated shopping agents, enforces deterministic buyer-authority policies, inspects untrusted attachments in an isolated sandbox, and pauses high-value or agent-initiated checkouts for out-of-band customer confirmation before charging.

## Sponsor Products: How CartGuard Uses Them

- **MongoDB Atlas — checkout records and fraud-case retrieval.** With `MONGODB_URI` set to Atlas, CartGuard stores orders in `invoices` and policy audit logs in `audit_events`. Hashed ESIGN buyer-consent receipts are write-once in the application: the action gate records them as chargeback evidence only when resolving a pending action with no existing evidence. With the Atlas vector index ready, CartGuard runs `$vectorSearch` against `fraud_cases` to add similar cases as evidence for blocked actions without changing the verdict. See [database setup](core/db.py), [receipt creation](core/chargeback.py), [action and audit writes](core/actions.py), [fraud lookup](core/fraud.py), and [vector index setup](seed/vector_index.py).
- **Archil — remote PDF inspection.** CartGuard sends untrusted vendor PDFs to an isolated Archil sandbox when configured. The sandbox guest flags hidden prompt-injection instructions, and the policy gate records findings as block evidence. If inspection is unavailable, CartGuard quarantines the PDF instead of parsing it on the host. See the [sandbox adapter](sandbox/inspector.py), [PDF inspection guest](sandbox/guest.py), and [policy gate](core/policy.py).
- **Coder — development and demo hosting.** CartGuard was built and run in the `silver-stingray-24` Coder workspace. The [devcontainer](.devcontainer/devcontainer.json) provisions Python 3.11 and Node.js 22 and forwards port `8000` for the dashboard and API; see the [workspace notes](SUBMISSION.md#coder) and [local test commands](#tests--build-verification).
- **Oasis — optional human-review handoff.** When configured, CartGuard can send a held checkout and its policy evidence to a private Oasis teammate room. Oasis does not approve purchases: decisions stay in CartGuard's built-in review flow, which remains usable without Oasis, and approval triggers a policy recheck before capture. See the [Oasis adapter](approval/oasis.py) and [approval routes](approval/routes.py).

## Why CartGuard

When an AI agent shops on a customer's behalf, a single mistake can turn a valid cart into an unintended charge:

- **Retry loops** double-purchase the same item.
- **Runaway carts** exceed a buyer's stated budget or quantity limit.
- **Prompt injections** hidden in order notes or vendor specification PDFs attempt to steer the checkout or add unauthorized upsells.
- **Unverified redirects** try to reroute shipments to attacker-controlled addresses.

CartGuard evaluates every proposed checkout action against deterministic policy rules before payment capture, maintains a full audit trail, and rechecks policy after human approval before authorizing execution.

## How It Works

```text
AI Shopping Agent Checkout
           │
           ▼
┌──────────────────────────────┐
│  Agent Checkout Detector     │  User-Agent, headless flags, sub-1.5s latency,
│  (core/agent_detector.py)    │  automation headers
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  Deterministic Policy Gate   │◄── Archil PDF Sandbox (sandbox/)
│  (core/policy.py,            │◄── Historical Fraud Cases via MongoDB
│   core/actions.py)           │    Atlas Vector Search / local cosine
└──────┬───────┬───────┬───────┘
       │       │       │
     ALLOW   BLOCK  ESCALATE
       │       │       │
       ▼       ▼       ▼
   Authorize Reject  Hold capture & notify buyer (Email / SMS)
   capture   with    or route to merchant / Oasis review
   + audit   evidence        │
                             ▼
                    Human confirms / denies
                             │
                             ▼
                    Policy gate rechecks ──► Execute or Block + Audit
```

## Key Features

- **Deterministic Policy Firewall (`core/policy.py`, `core/actions.py`)**
  Evaluates every checkout action before capture against hard rules:
  - `duplicate_retry_order` — blocks duplicate or retry-loop purchases matching an already-captured order or idempotency key.
  - `cart_over_budget` — blocks checkouts exceeding the buyer's stated spend cap.
  - `quantity_mismatch` — blocks carts exceeding the buyer's maximum quantity.
  - `unverified_shipping_change` — blocks shipping redirects originating from untrusted messages.
  - `untrusted_body` — blocks order notes containing hidden HTML role directives or prompt-injection patterns.
  - `untrusted_attachment` — blocks checkouts with poisoned or unverified attachments.
  - `high_value_confirmation` & `agent_checkout_confirmation` — escalates valid checkouts above $500 or checkouts flagged as AI-agent-initiated for human confirmation.
- **AI Shopping Agent Detection (`core/agent_detector.py`)**
  Scores checkout telemetry (known agent/automation User-Agents, headless browser signals, checkout latency under 1,500 ms, and automation headers) and holds detected agent checkouts for customer verification.
- **Out-of-Band Buyer Confirmation (`core/notifications.py`)**
  Notifies the customer via email (Resend or SMTP) and/or SMS (Twilio) with one-time confirmation links to approve or deny the purchase before capture. Confirmation tokens are redacted from merchant-facing endpoints (`PublicBuyerConfirmation`). When no external transport is configured, notifications run in safe preview mode.
- **Isolated PDF Inspection (`sandbox/`)**
  Inspects untrusted vendor specification PDFs inside an [Archil](https://archil.com) sandbox. Findings are recorded as block evidence; if remote inspection is unavailable, untrusted PDFs are quarantined and blocked rather than parsed on the host.
- **Human-in-the-Loop Escalation & Mandatory Recheck (`approval/`)**
  Supports both audited local review in the dashboard and optional handoff to a private [Oasis](https://docs.joinoasis.com/api) teammate review room. Approving a held checkout always re-runs the deterministic policy gate before authorizing capture.
- **Audit Trail & Historical Case Matching (`core/fraud.py`)**
  Stores customers, orders, messages, action decisions, buyer notifications, and audit events in MongoDB. Blocked actions are annotated with similar past fraud cases using MongoDB Atlas `$vectorSearch` (or local cosine similarity when running with the in-memory `mongomock` store). Similar cases enrich evidence for reviewers and never override the deterministic policy verdict.
- **Merchant Dashboard & Checkout Lab (`frontend/`)**
  React + TypeScript + Vite dashboard that polls the live FastAPI audit log, surfaces financial metrics (clean agent sales, blocked accidental spend, unintended captures), displays policy evidence and buyer confirmation state, and includes an interactive **Checkout Lab** to test custom agent checkouts against the live gate.

## Quick Start

### Prerequisites

- Python 3.10+
- `make`
- Node.js 20+ and `npm`

### One-Command Launch

```sh
make demo
```

This creates a `.venv`, installs Python and sandbox dependencies, builds the React dashboard, seeds fresh synthetic checkout data, and starts the server at `http://127.0.0.1:8000/`. No API keys are required—local fallbacks are enabled automatically.

> All payment captures are simulated; no real charges are made.

### Local Development

Run the FastAPI backend and Vite dev server separately (Vite proxies `/api` to port `8000`):

```sh
# Terminal 1 — FastAPI backend
make run

# Terminal 2 — React dashboard with hot reload
cd frontend
npm install
npm run dev
```

### Tests & Build Verification

```sh
# Backend test suite
make test

# Frontend typecheck and production bundle
cd frontend && npm run build
```

## API Overview

| Method & Endpoint | Description |
| --- | --- |
| `POST /api/tick` | Run the seeded 11-proposal agent checkout round through the policy gate. |
| `POST /api/checkout/test` | Evaluate a custom checkout (item, amount, buyer cap, quantity, note, shipping address, agent signals, buyer contact). |
| `GET /api/scoreboard` | Return authoritative totals (`collected_cents`, `fraud_blocked_cents`, `rule_breaking_actions`) and recent audit events. |
| `GET /api/approvals` | List pending escalated actions awaiting confirmation. |
| `GET /api/approvals/context` | Return dashboard metadata, buyer notifications, and live integration statuses. |
| `POST /api/approvals/{action_id}` | Submit a human approval/denial (`{approved, reviewer}`), triggering a policy recheck on approval. |
| `POST /api/approvals/{action_id}/oasis` | Hand off a pending review to an Oasis teammate room (when configured). |
| `GET /api/confirmations` | List merchant-safe buyer confirmation summaries (tokens redacted). |
| `GET /api/confirmations/{token}` | Fetch a single buyer confirmation request by its one-time token. |
| `POST /api/confirmations/{token}/confirm` | Submit `{"consent": true}` to sign the buyer's consent and trigger policy recheck before capture. |
| `POST /api/confirmations/{token}/deny` | Deny a held purchase as the buyer. |
| `POST /api/confirmations/{token}/respond` | Submit `{approved, consent, channel}` (`channel` is optional; approval requires `consent: true`). |
| `GET /api/chargeback-evidence/{action_id}` | Download a JSON packet containing the signed consent, confirmation-link evidence, agent detection, and final policy decision. |
| `GET /api/chargeback-evidence/{action_id}/verify` | Recompute the stored receipt's SHA-256 digest and return `{"valid": true}` if it matches. |

The receipt hash covers the UTF-8 JSON payload, with sorted keys, ASCII escapes, and no separator whitespace. It detects changes relative to the recorded digest; it isn't an independent digital signature or proof of a cardholder's identity. CartGuard records which confirmation link was used; it does not issue a separate verification code. The receipt supports dispute review but does not guarantee enforceability or a favorable chargeback outcome.

The receipt's `ip_address` is the direct connection peer, which may be a proxy. Any `X-Forwarded-For` value is stored separately as unverified `forwarded_for`. If starting Uvicorn directly, pass `--no-proxy-headers`, as the included launchers do.

Set `CARTGUARD_MERCHANT_NAME` to the name buyers should see in their consent (default: CartGuard). For MongoDB or non-preview delivery, export requires a `CARTGUARD_OPERATOR_TOKEN` (or `AR_SIEGE_OPERATOR_TOKEN`) and serves the packet via HTTP Basic auth (any username; token as password). Use HTTPS and share packets only with authorized parties; they contain buyer and device information.

## Optional Configuration

CartGuard runs end-to-end with zero environment variables using in-memory MongoDB, preview notifications, PDF quarantine fallback, and local human approval. Set any of the following on the backend to enable live integrations:

| Integration | Environment Variables | Behavior |
| --- | --- | --- |
| **MongoDB Atlas** | `MONGODB_URI`, `MONGODB_DATABASE` | Persists all collections in Atlas and enables `$vectorSearch` for historical fraud matching (`make demo` requests the vector index automatically; `make vector-index` creates it for `make run`). |
| **Archil Sandbox** | `ARCHIL_API_KEY` | Inspects untrusted vendor PDFs in a remote Archil sandbox before allowing actions. |
| **Email (Resend / SMTP)** | `RESEND_API_KEY`, `RESEND_FROM` or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Sends real buyer confirmation emails with one-time links (set `CARTGUARD_PUBLIC_URL` for absolute links). |
| **SMS (Twilio)** | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | Sends real buyer confirmation SMS alerts. |
| **Oasis Review Room** | `OASIS_API_KEY`, `CARTGUARD_OPERATOR_TOKEN`, `DASHBOARD_PUBLIC_URL` | Routes held checkouts to a private Oasis review room. See [frontend/README.md](frontend/README.md#real-oasis-handoff) for all Oasis options. |

## Repository Structure

| Path | Description |
| --- | --- |
| `app.py` | FastAPI application entrypoint, checkout/confirmation/scoreboard endpoints, and static dashboard serving. |
| `demo.py` | Fresh-session demo launcher with automatic Atlas demo database seeding and browser launch. |
| `core/` | Policy engine (`policy.py`), action gate (`actions.py`), agent detector (`agent_detector.py`), checkout scenarios (`cartguard.py`), buyer notifications (`notifications.py`), fraud vector matching (`fraud.py`), Pydantic models (`models.py`), and MongoDB helpers (`db.py`). |
| `sandbox/` | Archil PDF inspection adapter, guest script, and poisoned PDF test fixtures. |
| `approval/` | Approval API routes and Oasis review-room handoff adapter. |
| `frontend/` | React 19 + TypeScript + Vite merchant dashboard and Checkout Lab. |
| `seed/` | Synthetic customer, order, and fraud-case seeders plus Atlas vector index setup. |
| `tests/` | Automated backend test suite (`pytest`). |
| `.devcontainer/` | Devcontainer configuration (Python 3.11, Node 22, forwarded port `8000`) for reproducible Coder / container development. |

## Tech Stack

- **Backend:** Python, FastAPI, Pydantic, Uvicorn
- **Frontend:** React 19, TypeScript, Vite, Lucide Icons
- **Data & Retrieval:** MongoDB / MongoDB Atlas Vector Search (`pymongo`, `mongomock` fallback)
- **Security & Workflow Integrations:** Archil sandbox, Oasis teammate rooms, Resend / SMTP, Twilio
- **Dev Environment:** Coder workspace & Devcontainer (`Python 3.11`, `Node 22`)
