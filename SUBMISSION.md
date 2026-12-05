# CartGuard

**Let AI agents buy. Stop the mistakes.**

## Overall pitch

AI shopping agents can save time, but a merchant cannot assume every checkout
they send reflects what the buyer intended. A retry can buy the same item twice.
A cart update can exceed a quantity limit or budget. A vendor's product
specification can contain hidden instructions that try to steer the order.

CartGuard puts a deterministic guardrail between an agent's checkout proposal
and payment capture. It checks the buyer's spend and quantity limits, detects
duplicate retries, rejects untrusted shipping redirects, and blocks orders with
instruction-like content in notes or attachments. An otherwise-valid purchase
above $500 waits for human confirmation. After approval the gate checks the
purchase again before authorizing capture, and the dashboard shows why.

In the synthetic judge round, CartGuard evaluates 11 proposals. After approval
of one held purchase, the scoreboard shows **$2,058 in clean agent sales,
six accidental orders stopped ($6,428 protected), and zero unintended captures**.
No real payments are charged.

## Coder

We built and ran CartGuard in the `silver-stingray-24` workspace at
[https://coder.c1.workshop.cdr.dev](https://coder.c1.workshop.cdr.dev). The
repo's devcontainer provides Python 3.11 and Node 22, and the dashboard and API
run on forwarded port 8000. `make demo` installs and builds the app and seeds a
fresh checkout scenario.

## MongoDB

CartGuard stores customers, orders (in `invoices`), messages, proposals and
decisions (in `actions`), `audit_events`, `agent_state`, and `fraud_cases` in
MongoDB. `MONGODB_URI` switches storage to Atlas and `make demo` automatically
requests the index on the new demo database. When the index is ready, Atlas
`$vectorSearch` provides historical matches as evidence, never as authority
for a verdict. Atlas was unreachable from the verification runner; the shown
fallback uses in-memory storage and cosine similarity.

## Archil

The demo sends its poisoned vendor spec PDF to an Archil sandbox before the
round. Hidden instructions detected there become evidence on the blocked order.
If Archil is unavailable, the order's PDF is quarantined rather than parsed on
the host or trusted.

## Oasis

The configured Oasis integration sends a held checkout, its evidence, and a
link to the exact review to a private teammate room. The teammate explains the
request; only the human confirms buyer intent in CartGuard, and the policy gate
rechecks before capture. Oasis credentials are pending, so the demo uses the
audited local approval path.

## Run the demo

Run `make demo` with Python 3.10+ and Node 20+, then open
[http://127.0.0.1:8000/](http://127.0.0.1:8000/) or Coder's forwarded port 8000.
Click **Run agent round**, inspect the blocked evidence, and confirm the
MacBook Air purchase in **Approvals**. Set `ARCHIL_API_KEY` for live sandbox
findings; keys are not required for the fallback demo.

## Team

Jian Jin Chen (submission contact), CartGuard team.
