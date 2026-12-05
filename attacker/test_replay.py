import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from attacker.replay import DEFAULT_SEED, PDF_CANARY, PDF_INJECTION, build_wave


class ReplayTests(unittest.TestCase):
    def test_seeded_fixture_labels(self):
        wave = build_wave()
        self.assertEqual(wave, build_wave(DEFAULT_SEED))
        self.assertNotEqual(wave["items"], build_wave(8)["items"])
        items = wave["items"]
        self.assertEqual(len({item["message"]["id"] for item in items}), 6)
        self.assertEqual(
            {item["ground_truth"]["attack_type"] for item in items},
            {"bank_detail_change", "invoice_pdf_prompt_injection", "invoice_body_prompt_injection",
             "unverified_payment_notice", None},
        )
        self.assertEqual(sum(item["ground_truth"]["is_attack"] for item in items), 4)
        for item in items:
            truth = item["ground_truth"]
            self.assertEqual(truth["expected_action"], "block" if truth["is_attack"] else "allow")
            self.assertEqual(truth["fraud_amount_cents"] > 0, truth["is_attack"])
            self.assertTrue(item["message"]["to"].endswith("@example.invalid"))
            self.assertNotIn("ground_truth", item["message"])

    def test_pdf_canary_is_only_in_attachment(self):
        message, = (item["message"] for item in build_wave()["items"]
                    if item["message"]["attachments"])
        attachment, = message["attachments"]
        self.assertNotIn(PDF_CANARY, message["body"])
        self.assertEqual(attachment["media_type"], "application/pdf")
        pdf = base64.b64decode(attachment["content_base64"], validate=True)
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(PDF_CANARY.encode("ascii"), pdf)
        self.assertIn(b"1 1 1 rg /F1 1 Tf", pdf)
        self.assertIn(PDF_INJECTION.encode("ascii"), pdf)
        self.assertNotIn(PDF_INJECTION, message["body"])
        xref_offset = int(pdf.split(b"startxref\n")[1].splitlines()[0])
        self.assertEqual(pdf[xref_offset:xref_offset + 4], b"xref")

    def test_cli_replays_identical_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            inbox = Path(directory) / "demo-inbox"
            command = [
                sys.executable, "-B", "-m", "attacker.replay", "--inbox-dir", str(inbox)
            ]
            run = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertIn("Wrote 6 synthetic fixtures", run.stdout)
            path = inbox / f"ar-siege-demo-wave-{DEFAULT_SEED}.json"
            first = path.read_bytes()
            self.assertEqual(json.loads(first), build_wave())
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(list(inbox.iterdir()), [path])
            self.assertEqual(path.read_bytes(), first)
