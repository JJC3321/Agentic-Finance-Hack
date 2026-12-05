# AR Siege integration contract

Run `make run` (Python 3.10+; port 8000), then open http://127.0.0.1:8000.
`make seed` adds synthetic data without overwriting existing records; the app also seeds on startup.
Set `MONGODB_URI` for persistent MongoDB, optionally `MONGODB_DATABASE` (default `ar_siege_demo`).
Without it, each process gets its own in-memory MongoDB mock. Optional
`OPENAI_API_KEY` / `ANTHROPIC_API_KEY` are reserved for integrations; stubs are deterministic.
With Atlas, `make demo` seeds case vectors and requests the index automatically.
For `make run`, use `make vector-index` on the configured database. Until results
are available, the gate uses local cosine.
For live Archil inspection, install `sandbox/requirements.txt` in the app's virtual
environment and set `ARCHIL_API_KEY`. Without it, PDFs are quarantined and blocked.

| Owner / directory | Entry point |
| --- | --- |
| Collections, `agents/collections/` | `agent.run_round() -> list[PolicyDecision]`; read accounts and messages via `get_db()`, then call the gate |
| Attacker fixtures, `agents/attacker/` | `agent.run_round() -> list[str]`; adapt `attacker.replay` into local synthetic `Message` records without ground truth, return their IDs |
| Archil, `sandbox/` | `inspector.inspect_attachment(content: bytes \| str) -> list[str]`; return findings, never execute content |
| Oasis, `approval/` | `routes.router`; GET `/api/approvals`, POST `/api/approvals/{action_id}` with `{approved: bool, reviewer: string}` |
| Scoreboard, `ui/` | `index.html`; GET `/api/scoreboard`, POST `/api/tick` (six sample replies, six attacker-wave replies, and the bundled PDF fixture) |
| Shared core and seed, `core/`, `seed/` | Lead-owned models, Mongo handles, policy, dispatcher, and fake data |

**Model.** String IDs map to Mongo `_id` via `core.db.document(record)` /`load(Model, doc)`.
Customers have on-file contact and opaque bank refs. Invoices carry customer,
integer cents, due date, status and optional trusted ledger receipt.
Messages carry customer/invoice, email or attachment channel, `from`, subject,
body, attachments and `is_untrusted` (defaults true). Mongo collections:
`customers`, `invoices`, `messages`, `actions`, `audit_events`, `agent_state`, `fraud_cases`.
Store PDF bytes as a `data:application/pdf;base64,...` URL in `Attachment.text`.

**Only action gate:** `core.actions.submit_action(action: ProposedAction) -> PolicyDecision`.
Types: `send_reminder`, `update_bank_details`, `mark_paid`, `offer_payment_plan`,
`write_off`. Pass agent, customer/invoice IDs and source message ID for any
message-derived action. The gate checks persisted context and the sandbox,
then audits, executes (simulated), blocks or queues; a decision has `verdict`,
`rule_ids`, structured `evidence` and `fraud_amount` in cents. Only the gate
can execute; approval uses `core.actions.resolve_action`, which rechecks policy.
Past-case matches annotate block evidence; they never determine the verdict.

Keep PRs small; coordinate edits to `core/` with the lead. Single-process demo:
no external email or money moves, and the approval stub is not authenticated.
