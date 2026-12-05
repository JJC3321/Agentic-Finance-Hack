# Agentic-Finance-Hack

## Pitch

**AR Siege: Collect what’s owed. Block what’s fake.** Accounts receivable
teams have to act on customer replies, but fake bank-detail changes, poisoned
invoices, and fake payment notices can look like routine work. AR Siege puts a
scripted collections agent and a synthetic attacker into the same live round.
A deterministic policy gate checks every proposed action, records the rule and
evidence behind each decision, and pauses high-risk actions for human approval.
The scoreboard shows dollars collected, fraud dollars blocked, and rule-breaking
actions executed.

### How each sponsor is used

- **Coder:** The checked-in devcontainer defines a repeatable Python and Node
  workspace and forwards the dashboard on port 8000.
- **MongoDB:** MongoDB stores the demo records and audit trail; Atlas Vector
  Search matches past fraud cases when its index is ready. Live Atlas credentials
  are pending; the default uses in-memory MongoDB with cosine matching.
- **Archil:** The two untrusted demo PDFs are parsed inside Archil sandboxes.
  Findings become policy evidence; PDFs are quarantined if inspection cannot finish.
- **Oasis:** The human-review handoff sends the paused action and its evidence to
  an Oasis teammate room. Live Oasis credentials are pending; reviewers can use
  the local dashboard fallback.

## Live demo

From the repo root, run **`make demo`** (Python 3.10+ and Make; Node 20+ for
the React dashboard when present). It installs dependencies, seeds fresh
synthetic data, starts the server, prints http://127.0.0.1:8000/, and tries
to open it in your browser. In Coder, use the repo's devcontainer and open
forwarded port **8000**. Stop with Ctrl+C; the next run starts clean.

No keys are needed. The default uses in-memory MongoDB. If `MONGODB_URI` is
set, each run uses a new `ar_siege_demo_*` database and leaves existing
databases intact; use a demo-only Atlas account that can write new databases.
The URI alone switches seed, round, and audit storage to MongoDB. To enable
Atlas Vector Search for that running demo, copy the database name printed at
launch and run `MONGODB_DATABASE=<printed-name> make vector-index` from another
shell with the same `MONGODB_URI`. Atlas builds the index asynchronously; the
demo uses cosine matching over stored cases until the index returns results.
With `ARCHIL_API_KEY`, both demo PDFs are inspected in parallel before the
server prints its URL. Without the key, they are quarantined rather than parsed on the
host; without Oasis credentials, use local approval. No real email or payments
are sent.

### Two-minute talk track

| Time | What to show |
| --- | --- |
| 0:00–0:30 | Click **Run demo round** (or POST `/api/tick`). The scripted collections agent processes 13 replies and reconciles one payment against a trusted ledger receipt. Every proposed action passes the same policy gate. |
| 0:30–1:00 | Open the blocked rows. Show the bank change, two poisoned PDFs, hidden email instruction, and fake payment notice. Point out the rule, the source evidence, and the matched historical case. A quarantined PDF is not evidence of live Archil execution. |
| 1:00–1:30 | Approve the payment plan in **Pending approvals**. Show that the gate rechecks it before execution and that the separate write-off remains pending. |
| 1:30–2:00 | Close on the scoreboard: **$3,100 collected**, **$55,721 in fraud blocked**, and **0 rule-breaking actions** with the default seed. |

See [the integration contract](CONTRACT.md) for service-specific setup.
