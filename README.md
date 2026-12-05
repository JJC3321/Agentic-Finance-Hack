# Agentic-Finance-Hack

## Live demo

From the repo root, run **`make demo`** (Python 3.10+ and Make; Node 20+ for
the React dashboard when present). It installs dependencies, seeds fresh
synthetic data, starts the server, prints http://127.0.0.1:8000/, and tries
to open it in your browser. In Coder, use the repo's devcontainer and open
forwarded port **8000**. Stop with Ctrl+C; the next run starts clean.

No keys are needed. The default uses in-memory MongoDB. If `MONGODB_URI` is
set, each run uses a new `ar_siege_demo_*` database and leaves existing
databases intact; use a demo-only Atlas account that can write new databases.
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
