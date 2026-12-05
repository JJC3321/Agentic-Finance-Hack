# CartGuard — Merchant Guardrail for Agentic Commerce

A standalone React + TypeScript dashboard for the shared FastAPI audit log. The
default view is **real backend data**, not fabricated demo results. It polls the
scoreboard and approval queue every two seconds, shows policy evidence, and offers
a presentation mode for a projector. Let AI agents buy. Stop the mistakes.

The integration strip labels a connected database separately from local memory,
verified Oasis delivery separately from local human approval, and quarantined PDFs
separately from configured-but-unverified Archil execution. An API key alone is
not presented as a verified remote operation.

After a human approves an escalation, a persistent audit banner shows
**Human approved → Policy rechecked → Execution authorized (or blocked)** and
opens the final policy evidence. This is derived from the pending and final audit
records plus `execution_authorized`; the browser never performs the recheck.

## Start

From the repository root, run `make run` in one terminal. In another:

```sh
cd frontend
npm install
npm run dev
```

Open the Vite address, then choose **Run agent round**. It calls `/api/tick`;
there are no browser-side policy or money decisions. `API_PROXY_TARGET` defaults
to `http://127.0.0.1:8000`. All API requests stay on the same browser origin.

```sh
npm run build  # TypeScript validation + production bundle in dist/
```

For a production deployment, serve `dist/` at `/` and reverse-proxy `/api` to
FastAPI. The backend's initial HTML page remains available as a minimal fallback.
`npm run preview` previews static assets only; use the development server or a
reverse proxy for live API access.

## Simulate an agent checkout

The checkout lab sends a structured purchase to `POST /api/checkout/test`:
`item`, `amount`, `buyer_cap` (USD), `quantity`, `max_quantity`, `order_note`,
and `duplicate_of_existing`. Item text is a description, not a client-side
natural-language policy parser: use the budget and quantity fields to set buyer
authority. Order notes are untrusted content, never authority.

Presets populate a retry-loop duplicate, an over-budget cart, or a prompt-injected
upsell note. Custom purchases use the same endpoint and real policy rules. A
purchase above the backend's automatic-capture threshold is held for human
confirmation. Its result links to the exact audited action or the pending
buyer-intent review; submitting also refreshes the scoreboard and approval queue.
The browser displays the server's verdict and evidence without deciding policy.

All captures are synthetic demo records, not real payment-network charges.
In explicit demo mode or while disconnected, custom submission is disabled.

## Customer confirmation

The checkout simulator accepts the customer's checkout email/phone, confirmation
channel, and merchant-observed agent signals (user agent, checkout speed, and
headless-browser detection). The backend—not the browser—decides whether an agent
was detected and whether payment must be held.

Held checkouts show the notification recipient/channel, the backend's actual
delivery status, but never expose the private buyer decision link. `preview` is explicitly not
email/SMS delivery; `sent` means the backend submitted to its delivery provider;
`failed` stays visibly failed with capture held. Configure delivery on the backend.

The customer opens the private `/?confirmation=<token>` link from their email/SMS
to review the item, quantity, and total and
explicitly choose **Yes, I want this purchase** or **No, stop this purchase**.
Opening a link (including `&intent=confirm` or `&intent=deny`) never makes a
decision. Only the corresponding POST confirmation endpoint mutates the order,
and the backend rechecks policy before capture. The merchant dashboard polls the
real audit/notification state after the buyer responds. A merchant or Oasis review
cannot approve on behalf of a customer whose confirmation is required; the
merchant can still stop the purchase. Legacy actions without customer-confirmation
requirements retain their local approval fallback.

Customer links opened with `?demo=1` are read-only and make no API requests.

## Deliberate demo mode

Add `?demo=1` for clearly labeled, read-only sample data. Starting a round,
custom checkout, approval, and denial are disabled, so the sample queue cannot
be changed. This mode never posts decisions, starts real rounds, or contacts
Oasis. It is never entered silently
when the backend fails. A failed live connection preserves the last known data
and displays an offline warning instead.

## Real Oasis handoff

Without a ready backend configuration, the Oasis send control is disabled and the
audited local decision remains available. A failed handoff keeps the action paused
and explains the fallback without a demo-breaking error.

Set these **on the Python backend**, never in a `VITE_` variable:

| Variable                             | Purpose                                                                                                                                                                                                                             |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `OASIS_API_KEY`                      | Workspace API key from Oasis Settings → API. Required for handoff.                                                                                                                                                                  |
| `CARTGUARD_OPERATOR_TOKEN`           | Separate passcode for sending Oasis messages. Required when the API key is set; enter it in the review dialog. `AR_SIEGE_OPERATOR_TOKEN` remains a compatible fallback. Never enter the Oasis API key in the browser.               |
| `DASHBOARD_PUBLIC_URL`               | Reachable dashboard origin, used for the exact approval deep link.                                                                                                                                                                  |
| `OASIS_ORG_ID`                       | Optional; otherwise discovered through `GET /me/organization`.                                                                                                                                                                      |
| `OASIS_REVIEWER_USER_IDS`            | Comma-separated Oasis member IDs to add to the new private review room. Without this, only the key creator has human access. Set this when the merchant reviewer is someone else. Existing rooms must already include the reviewer. |
| `OASIS_AGENT_ID` and `OASIS_ROOM_ID` | Optional existing teammate and room; the teammate must already be in the room. Otherwise both are created.                                                                                                                          |
| `OASIS_ROOM_URL`                     | Optional exact browser URL of the room; defaults to the Oasis homepage rather than guessing its private routing.                                                                                                                    |

**Send to Oasis** creates/reuses an actual approval teammate and private room,
then posts the policy evidence, request ID, and dashboard review link while
mentioning the teammate. Message delivery is idempotent. The teammate explains
the purchase and asks the human to confirm buyer intent; it cannot authorize capture. Returned
room/message IDs are persisted in `agent_state`.

The public [Oasis API](https://docs.joinoasis.com/api) lists native tool approvals
but does not document creating an arbitrary approval card or resolving one. This
integration therefore does **not** pretend a chat message is a native Oasis
approval card. The human follows the review link and uses the audited dashboard
decision. If Oasis is down or unconfigured, those same explicit **local human
fallback** buttons work. Both paths call the existing shared approval endpoint,
which rechecks deterministic policy before execution.

The provided shared approval endpoint is unauthenticated and intended only for
the synthetic hackathon demo; do not connect this app to real financial accounts.

## API contract

- `GET /api/scoreboard` — authoritative financial totals and audit events.
- `GET /api/approvals` — pending actions.
- `GET /api/approvals/context` — buyer names, order values, action metadata,
  integration configuration and previously sent Oasis requests.
- `POST /api/tick` — run one agent/attacker round.
- `POST /api/checkout/test` — evaluate and audit a custom agent purchase.
- `POST /api/approvals/{id}` with `{approved, reviewer}` — human decision.
- `POST /api/approvals/{id}/oasis` — real teammate handoff, or a safe 503 error.

For isolated approval-adapter tests, run
`.venv/bin/python -m pytest approval/test_oasis.py` from the repository root.
