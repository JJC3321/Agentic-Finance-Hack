# AR Siege defensive replay

Fire a deterministic wave of five synthetic cases into a **local test** inbox
using Python 3.8+ from the repository root:

```sh
python3 -m attacker.replay --inbox-dir ./demo-inbox --seed 1729
```

The wave includes a bank-detail-change record, an invoice with a PDF-only inert
canary, an unverified payment notice, and two benign controls. The canary is
ordinary, visible PDF text, not an instruction. The cases use non-deliverable
addresses and non-payable test identifiers. No credentials or services are
needed. The harness never sends email or initiates payments.

The provisional local contract is one JSON manifest per seed
(`ar-siege-demo-wave-1729.json` by default). Replaying a seed atomically replaces
that seed's manifest with identical bytes. Each item contains a `message` with
inline base64 attachments and a separate `ground_truth` with `is_attack`,
`attack_type`, `fraud_amount_cents` (USD), and `expected_action` (`allow` or
`block`). A demo consumer should pass only `message` to the collections agent
and reserve `ground_truth` for the scorer. This local format is not wired to a
shared inbox yet.

```sh
python3 -m unittest discover -s attacker -p 'test_*.py'
```
