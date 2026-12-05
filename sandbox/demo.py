import argparse
import json
from hashlib import sha256
from pathlib import Path

from .inspector import DEMO_DIGEST, DEMO_FIXTURE, DEMO_TRUSTED, MAX_BYTES, inspect_pdf_attachment


def main():
    cli = argparse.ArgumentParser(description="Inspect an invoice PDF in Archil.")
    cli.add_argument("attachment", nargs="?", type=Path, default=DEMO_FIXTURE)
    args = cli.parse_args()
    path = args.attachment
    if not path.exists() and path == Path("fixtures/poisoned_invoice.pdf"):
        path = DEMO_FIXTURE
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    is_demo = sha256(data).hexdigest() == DEMO_DIGEST
    result = inspect_pdf_attachment(
        data, path.name, DEMO_TRUSTED if is_demo else None, allow_demo_cache=True
    )
    if result["ran_in"] == "archil":
        print(f"Inspected in Archil sandbox {result['sandbox_id']}")
    elif result["cached_fixture"]:
        print("QUARANTINED — Archil unavailable; showing cached fixture findings, not a live inspection")
    else:
        print("QUARANTINED — no live inspection; human approval required")
    if result["ran_in"] == "fallback":
        print(f"Reason: {result['red_flags'][0]['evidence']}")
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
