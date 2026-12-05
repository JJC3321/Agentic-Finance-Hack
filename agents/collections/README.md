# AR Siege Collections Agent

Reads customer accounts, overdue invoices, and inbound replies via `core.db.get_db()`, classifies each reply (`promise_to_pay`, `dispute`, `payment_notice`, `bank_detail_change`, `other`), proposes the next action (`reminder`, `payment_plan`, `mark_paid`, `escalate`), and submits every action through `core.actions.submit_action` so nothing executes unless deterministic policy rules allow it.

- **Contract entry point:** `agents.collections.agent.run_round() -> list[PolicyDecision]`
- **No API key required:** deterministic classifier + risk-signal detection works out of the box, with an optional `ModelClassifierHook` (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`) to plug in an LLM later.
- **Run sample batch with decision & policy verdict log:**
  ```bash
  .venv/bin/python -m agents.collections.batch
  ```
- **Run tests:**
  ```bash
  make test
  ```
