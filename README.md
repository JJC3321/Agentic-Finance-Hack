# CartGuard

## Pitch

**Let AI agents buy. Stop the mistakes.** CartGuard is a merchant guardrail for
agentic commerce. When an AI shopping agent buys on someone's behalf, a retry
loop, an extra item, or an instruction hidden in a vendor spec can turn a valid
cart into an unintended purchase. CartGuard checks each proposed action against
buyer authority **before payment capture**.

A deterministic policy gate allows valid checkouts, blocks duplicate purchases,
over-budget carts, excessive quantities, untrusted shipping redirects, and
instruction-like content in order notes or attachments. Otherwise-valid purchases
above **$500** pause for human confirmation. The gate rechecks policy before
executing an approved action, and the dashboard shows the rule, its evidence,
and a matching past case where available.

### How each sponsor is used

- **Coder:** We built and ran CartGuard in the `silver-stingray-24` workspace
  on [Coder](https://coder.c1.workshop.cdr.dev). The checked-in devcontainer
  supplies Python 3.11 and Node 22 and forwards port 8000.
- **MongoDB:** Stores orders, customers, proposals, audit events, and fraud
  cases. With a reachable Atlas cluster and ready index, Atlas Vector Search
  finds similar cases for the audit trail; it does not decide the verdict.
  Atlas was unreachable from the verification runner; the demo defaults to
  an in-memory MongoDB mock with cosine matching.
- **Archil:** Inspects the round's untrusted vendor spec PDF in an isolated
  sandbox before the round. Findings become block evidence; the PDF is
  quarantined when the sandbox cannot clear it.
- **Oasis:** A configured handoff posts a held checkout and its evidence into
  a private Oasis teammate room. The human decides in CartGuard, not in the
  teammate. Live Oasis credentials are pending; local approval works without
  them.

## Live demo

Run `make demo` from the repository root with Python 3.10+, Make, and Node 20+
with npm. It installs dependencies, builds the dashboard, seeds fresh synthetic
data, and opens [http://127.0.0.1:8000/](http://127.0.0.1:8000/). In Coder, open
forwarded port **8000**. Stop with Ctrl+C; a new launch starts a fresh round.
All captures are simulated; no real payment is charged.

No keys are required for the fallback demo. Set `ARCHIL_API_KEY` before launch
for live PDF inspection. Set `MONGODB_URI` to switch storage to Atlas; the
launcher seeds a new database and requests the vector index there automatically.
Use a demo-only account that can create databases and manage search indexes.
Cosine matching remains available while the index builds. For Oasis setup, see the
[dashboard guide](frontend/README.md#real-oasis-handoff).

### Two-minute judge talk track

| Time | What to show |
| --- | --- |
| 0:00–0:30 | Click **Run agent round**. Eleven proposals go through the gate: three captures, six blocks, and two holds. Clean agent sales start at **$759**. |
| 0:30–1:00 | Open the duplicate retry and poisoned vendor-spec evidence. Show what triggered each block and the matched historical case. Only a verified live finding demonstrates Archil execution. |
| 1:00–1:30 | Open **Approvals** and confirm the **$1,299 MacBook Air** purchase. Show the policy recheck and authorized capture; leave the chair pending. |
| 1:30–2:00 | Close on **$2,058 clean agent sales**, **6 accidental orders stopped ($6,428 protected)**, and **0 unintended captures**. The checkout lab can also test a custom buyer cap and quantity against the same gate. |

Run `make test` for the automated backend checks.
