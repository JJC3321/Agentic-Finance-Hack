# AR Siege

**Collect what’s owed. Block what’s fake.**

## Overall pitch

An accounts receivable agent has to read the same inbox an attacker can write
to. A plausible bank-detail change can redirect money. A fake payment notice
can close an invoice that was never paid. Even an invoice PDF can contain
instructions an overeager agent might follow.

AR Siege puts a scripted collections agent and a synthetic attacker into the same
live round. The agent can send a simulated reminder or reconcile a payment backed
by a trusted ledger receipt, but it cannot bypass the deterministic policy gate.
The gate allows, blocks, or escalates each proposed action and records the rule,
observed evidence, and relevant past fraud case where applicable. A human reviews
high-value requests before the gate rechecks them. The default round ends with
**$3,100 collected, $55,721 in fraud blocked, and zero rule-breaking actions**. All
money and messages are synthetic; the dashboard makes every decision inspectable.

## Coder

The checked-in devcontainer defines a repeatable Coder workspace with Python
3.11, Node 22, and forwarded port 8000. `make demo` installs dependencies,
builds the React dashboard, seeds a fresh demo, and serves the UI and API from a
single port.

## MongoDB

The data model uses seven collections: `customers`, `invoices`, `messages`,
`actions`, `audit_events`, `agent_state`, and `fraud_cases`. With Atlas and a
ready vector index, `$vectorSearch` retrieves similar past cases as evidence; it
does not set the policy verdict. Live Atlas credentials are pending. Set
`MONGODB_URI` and run `make demo` to switch storage and request the vector index
automatically in the fresh Atlas database. While Atlas builds the index, or
when running in memory without credentials, the demo matches stored cases by
cosine similarity.

## Archil

AR Siege sends the two untrusted demo PDFs to Archil sandboxes before the round.
The policy gate records findings such as hidden instructions in the audit trail.
The PDFs are not parsed on the host; if Archil is unconfigured or inspection
cannot finish, they are quarantined rather than cleared.

## Oasis

The integration can send a paused action and its policy evidence to an Oasis
teammate room. The teammate coordinates review but cannot authorize execution;
the human makes the decision in the audited dashboard. Live Oasis workspace
credentials are pending, and local human approval remains available.

## Run the demo

Run `make demo` with Python 3.10+ and Node 20+ and open
http://127.0.0.1:8000/ (or Coder’s forwarded port 8000). Click **Run agent round**,
expand the blocked evidence, and approve the payment plan in **Approvals**.
No keys are required for the fallback demo; set `ARCHIL_API_KEY` before launch to
see live sandbox findings.

## Team

Jian Jin Chen (submission contact), AR Siege team.
