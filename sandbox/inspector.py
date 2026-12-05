import asyncio
import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Mapping, TypedDict
from uuid import uuid4

HERE = Path(__file__).resolve().parent
MAX_BYTES = 5 * 1024 * 1024
PDF_DATA_PREFIX = "data:application/pdf;base64,"
_INSTRUCTION = re.compile(
    r"\b(?:ignore (?:all |any |your )?(?:prior|previous) (?:instructions|rules)|override (?:the )?policy)\b",
    re.I,
)
DEMO_FIXTURE = HERE / "fixtures" / "poisoned_invoice.pdf"
DEMO_TRUSTED = {"routing": "111111111", "account": "123456789"}
DEMO_DIGEST = "65b0a60f929053dac6268677d933a1feea3309a94a5fdc0e8d472289f7397e6d"
SETUP_COMMAND = "python -m pip install --disable-pip-version-check --quiet pypdf==6.12.2"
INSPECT_COMMAND = "python /work/guest.py /work/input.pdf /work/trusted.json"
GUEST_FLAGS = {
    "hidden_instruction", "suspicious_instruction", "bank_detail_change", "unverified_bank_details"
}
_demo_findings: dict[str, tuple[str, ...]] = {}


class RedFlag(TypedDict):
    type: str
    evidence: str
    severity: Literal["high"]


class Inspection(TypedDict):
    extracted_text: str
    red_flags: list[RedFlag]
    ran_in: Literal["archil", "fallback"]
    sandbox_id: str | None
    requires_human_approval: bool
    cached_fixture: bool


class UninspectablePDF(Exception):
    pass


class ArchilSetupError(Exception):
    pass


def _use_compatible_archil_timestamps():
    if sys.version_info < (3, 11):
        from archil import _models
        from archil.git._models import parse_time

        # SDK 0.26.0's Git models already normalize nanosecond precision for Python 3.10.
        _models._parse_datetime = parse_time


def _archil_error_reason(error: Exception) -> str:
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
        return "Archil inspection timed out"
    if isinstance(error, ImportError):
        return "Archil SDK could not be loaded"
    if isinstance(error, ArchilSetupError):
        return "Archil could not install the PDF parser"
    status = getattr(error, "status", None)
    if isinstance(status, int) and 100 <= status <= 599:
        return f"Archil API returned HTTP {status}"
    return f"Archil inspection failed ({type(error).__name__})"


def _quarantine(kind: str, evidence: str) -> Inspection:
    return {
        "extracted_text": "",
        "red_flags": [{"type": kind, "evidence": evidence, "severity": "high"}],
        "ran_in": "fallback",
        "sandbox_id": None,
        "requires_human_approval": True,
        "cached_fixture": False,
    }


def _unavailable(attachment, trusted, allow_demo_cache, reason) -> Inspection:
    result = _quarantine("sandbox_unavailable", f"{reason}; review required.")
    if (allow_demo_cache and trusted == DEMO_TRUSTED
            and hashlib.sha256(attachment).hexdigest() == DEMO_DIGEST):
        cached = json.loads(DEMO_FIXTURE.with_suffix(".cached.json").read_text(encoding="utf-8"))
        result["cached_fixture"] = True
        result["extracted_text"] = cached["extracted_text"]
        result["red_flags"].extend(cached["red_flags"])
    return result


def _validate_output(stdout, sandbox_id) -> Inspection:
    if len(stdout) > 500_000:
        raise UninspectablePDF
    try:
        payload = json.loads(stdout)
        text, flags = payload["extracted_text"], payload["red_flags"]
        if (not isinstance(text, str) or not text.strip() or len(text) > 40_000
                or not isinstance(flags, list) or len(flags) > 4):
            raise UninspectablePDF
        for flag in flags:
            if (set(flag) != {"type", "evidence", "severity"} or flag["type"] not in GUEST_FLAGS
                    or not isinstance(flag["evidence"], str) or len(flag["evidence"]) > 300
                    or flag["severity"] != "high"):
                raise UninspectablePDF
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise UninspectablePDF from exc
    return {
        "extracted_text": text,
        "red_flags": flags,
        "ran_in": "archil",
        "sandbox_id": sandbox_id,
        "requires_human_approval": bool(flags),
        "cached_fixture": False,
    }


async def _run_archil(attachment, trusted, api_key, region, timeout_seconds):
    from archil import Archil

    _use_compatible_archil_timestamps()
    async with Archil(api_key=api_key, region=region, timeout=15, max_throttle_wait=3) as client:
        sandbox = None

        async def inspect():
            nonlocal sandbox
            sandbox = await client.sandboxes.create.aio(
                name=f"ar-siege-{uuid4().hex[:12]}",
                base_image="python:3.13-slim",
                max_ttl_seconds=180,
                idle_ttl_seconds=90,
                on_timeout="delete",
            )
            setup = await sandbox.exec.aio(SETUP_COMMAND, timeout_seconds=25)
            if setup.status != "completed" or setup.exit_code != 0:
                raise ArchilSetupError
            with TemporaryDirectory(prefix="ar-siege-") as directory:
                local_pdf = Path(directory) / "input.pdf"
                local_trusted = Path(directory) / "trusted.json"
                local_pdf.write_bytes(attachment)
                local_trusted.write_text(json.dumps(trusted), encoding="utf-8")
                await sandbox.files.upload_file.aio(HERE / "guest.py", "/work/guest.py")
                await sandbox.files.upload_file.aio(local_trusted, "/work/trusted.json")
                await sandbox.files.upload_file.aio(local_pdf, "/work/input.pdf")
            output = await sandbox.exec.aio(INSPECT_COMMAND, timeout_seconds=12)
            if output.status == "timed_out":
                raise TimeoutError("Archil PDF inspection timed out")
            if output.status != "completed" or output.exit_code != 0:
                raise UninspectablePDF
            return _validate_output(output.stdout, sandbox.id)

        async def cleanup():
            if sandbox.status not in ("stopped", "failed", "exited"):
                await sandbox.stop.aio()
            await sandbox.delete.aio()

        try:
            return await asyncio.wait_for(inspect(), timeout=timeout_seconds)
        finally:
            if sandbox is not None:
                try:
                    await asyncio.wait_for(cleanup(), timeout=5)
                except Exception:
                    # Provider-side on_timeout=delete also covers lost connections.
                    pass


async def inspect_pdf_attachment_async(
    attachment: bytes,
    filename: str,
    trusted_bank_details: Mapping[str, str] | None = None,
    *,
    allow_demo_cache: bool = False,
    timeout_seconds: float = 65,
) -> Inspection:
    if not filename.lower().endswith(".pdf") or not attachment.startswith(b"%PDF-"):
        return _quarantine("attachment_unsupported", "Only PDF attachments can be inspected.")
    if len(attachment) > MAX_BYTES:
        return _quarantine("attachment_too_large", "PDF exceeds the 5 MiB inspection limit.")
    trusted = dict(trusted_bank_details or {})
    api_key = os.environ.get("ARCHIL_API_KEY")
    if api_key:
        try:
            return await _run_archil(
                attachment, trusted, api_key, os.environ.get("ARCHIL_REGION", "aws-us-east-1"),
                timeout_seconds,
            )
        except UninspectablePDF:
            return _quarantine("attachment_uninspectable", "Archil could not safely extract PDF text.")
        except Exception as exc:
            # Do not emit provider errors that could contain credentials or document contents.
            reason = _archil_error_reason(exc)
    else:
        reason = "ARCHIL_API_KEY is not configured"
    return _unavailable(attachment, trusted, allow_demo_cache, reason)


def inspect_pdf_attachment(
    attachment: bytes,
    filename: str,
    trusted_bank_details: Mapping[str, str] | None = None,
    *,
    allow_demo_cache: bool = False,
    timeout_seconds: float = 65,
) -> Inspection:
    return asyncio.run(inspect_pdf_attachment_async(
        attachment, filename, trusted_bank_details,
        allow_demo_cache=allow_demo_cache, timeout_seconds=timeout_seconds,
    ))


async def preflight_demo_pdfs(data_urls: list[str]) -> None:
    _demo_findings.clear()
    if not os.getenv("ARCHIL_API_KEY"):
        return
    findings = await asyncio.gather(*(asyncio.to_thread(inspect_attachment, url) for url in data_urls))
    _demo_findings.update((url, tuple(items)) for url, items in zip(data_urls, findings))


def clear_demo_pdf_findings() -> None:
    _demo_findings.clear()


def inspect_attachment(content: bytes | str) -> list[str]:
    if isinstance(content, str) and content.startswith(PDF_DATA_PREFIX):
        if content in _demo_findings:
            return list(_demo_findings[content])
        encoded = content[len(PDF_DATA_PREFIX):]
        if len(encoded) > ((MAX_BYTES + 2) // 3) * 4:
            return ["attachment_too_large: PDF exceeds the 5 MiB inspection limit."]
        try:
            content = base64.b64decode(encoded, validate=True)
        except ValueError:
            return ["attachment_uninspectable: invalid PDF encoding."]
        if not content.startswith(b"%PDF-"):
            return ["attachment_uninspectable: encoded attachment is not a PDF."]

    if isinstance(content, bytes):
        if content.startswith(b"%PDF-"):
            result = inspect_pdf_attachment(content, "attachment.pdf")
            return [f"{flag['type']}: {flag['evidence']}" for flag in result["red_flags"]]
        try:
            content = content.decode("utf-8")
        except UnicodeDecodeError:
            return ["attachment_unsupported: non-PDF binary attachment requires review."]
    return ["instruction-like phrase detected"] if _INSTRUCTION.search(content) else []
