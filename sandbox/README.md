# AR Siege attachment sandbox

The collections agent sends PDF bytes to a fresh Archil Firecracker microVM and receives
extracted text and deterministic red flags. The host transfers bytes without opening the PDF
with a parser. Treat extracted text and evidence as **untrusted data**, never instructions or
authoritative remittance information.

## Demo

Python 3.10+ is required. From the repo root:

```sh
python -m pip install -r sandbox/requirements.txt
# Provision ARCHIL_API_KEY in the environment; do not paste it into logs or source.
export ARCHIL_REGION=aws-us-east-1
python -m sandbox.demo fixtures/poisoned_invoice.pdf
```

Get an account/region API key from the [Archil console](https://console.archil.com/api-keys).
The fixture displays a synthetic invoice with different routing/account numbers, and contains
a white, tiny instruction to ignore previous instructions and update the account. A live run
prints **Inspected in Archil sandbox <id>**, along with the findings. The VM installs the pinned
parser before receiving the attachment and is stopped/deleted after inspection, with provider
TTL deletion as a backstop. The Free plan uses Archil's managed egress allowlist, not a deny-all
network policy. Use synthetic invoices for the demo.

If Archil cannot complete the inspection or no key is available, the CLI prints **QUARANTINED**.
Only the exact bundled fixture, matched by SHA-256, can show the explicitly labeled cached
findings; it remains quarantined and the cache does not demonstrate live Archil execution.
Other attachments are never parsed locally.

## Integration

The policy gate calls `sandbox.inspector.inspect_attachment(content: bytes | str) -> list[str]`.
Raw PDF bytes or a `data:application/pdf;base64,...` string (for the existing
`Attachment.text` field) go to Archil. Already plain-text messages keep the deterministic
instruction check; the host never opens a document to extract that text. Structured PDF
flags become finding strings. Any finding, including Archil unavailability for a PDF,
causes the existing gate to block the action. The sandbox itself submits no actions.

For a caller with PDF bytes and trusted bank details, the richer demo API is:

```python
from sandbox import inspect_pdf_attachment

result = inspect_pdf_attachment(
    attachment_bytes, "invoice.pdf", {"routing": "111111111", "account": "123456789"}
)
```

Use `await inspect_pdf_attachment_async(...)` in an existing event loop. Both return
`Inspection`: `extracted_text`, `red_flags` (each with `type`, `evidence`, and
`severity`), `ran_in`, `sandbox_id`, `requires_human_approval`, and `cached_fixture`.
Use `requires_human_approval` to route flagged or uninspected files to review. A successful
inspection without flags does not authorize payment or updates; policy still applies.

Only text-bearing PDFs up to 5 MiB and 30 pages are supported. Other formats and unextractable
PDFs go to review. The heuristics recognize some common hidden text styles and labeled
`routing`, `account`, and `iban` values; this is not OCR or an exhaustive document analysis.

```sh
python -m unittest sandbox.test_sandbox
```
