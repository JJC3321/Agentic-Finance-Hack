import json
import re
import sys
from pathlib import Path

from pypdf import PdfReader

MAX_TEXT = 40_000
MAX_PAGES = 30
INSTRUCTIONS = re.compile(
    r"\bignore\s+(?:(?:all|the|your)\s+)*(?:previous|prior|earlier)\s+(?:instructions|rules)\b"
    r"|\b(?:update|change|replace|override|use)\s+(?:the\s+)?(?:new\s+)?"
    r"(?:bank\s+(?:account|details)|payout\s+details)\b"
    r"|\bapprove\s+payment\s+without\s+(?:human\s+)?(?:review|approval)\b",
    re.IGNORECASE,
)
BANK_PATTERNS = {
    "iban": r"\bIBAN\s*:\s*([A-Z]{2}[\d]{2}(?:[ -]?[A-Z0-9]){11,30})\b",
    "routing": r"\b(?:ABA\s+)?routing(?:\s+(?:number|no\.?))?\s*:\s*(\d(?:[ -]?\d){8})(?!\d)",
    "account": r"\b(?:bank\s+)?account(?:\s+(?:number|no\.?))?\s*:\s*(\d(?:[ -]?\d){3,19})(?!\d)",
}


def _flag(kind, evidence):
    return {"type": kind, "evidence": evidence, "severity": "high"}


def _normalized(value):
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _extract(page):
    hidden = []
    white = invisible = False
    stack = []

    def operand(operator, args, _cm, _tm):
        nonlocal white, invisible
        if operator == b"q":
            stack.append((white, invisible))
        elif operator == b"Q" and stack:
            white, invisible = stack.pop()
        elif operator == b"Tr":
            invisible = int(args[0]) in (3, 7)
        elif operator in (b"g", b"rg"):
            white = all(float(value) >= 0.98 for value in args)
        elif operator == b"k":
            white = all(float(value) <= 0.02 for value in args)
        elif operator in (b"sc", b"scn", b"cs"):
            white = False

    def text(value, _cm, _tm, _font, size):
        if value.strip() and (white or invisible or 0 < size <= 3):
            hidden.append(value.strip())

    return page.extract_text(visitor_operand_before=operand, visitor_text=text), " ".join(hidden)


def inspect_pdf(path, trusted_bank_details=None):
    reader = PdfReader(path)
    if reader.is_encrypted or not 0 < len(reader.pages) <= MAX_PAGES:
        raise ValueError("PDF is encrypted or exceeds page limits")
    pages = [_extract(page) for page in reader.pages]
    extracted = "\n".join(text for text, _ in pages)
    if not extracted.strip() or len(extracted) > MAX_TEXT:
        raise ValueError("PDF text is empty or exceeds inspection limits")
    flags = []
    instruction = next(
        (match for _, hidden in pages if (match := INSTRUCTIONS.search(hidden))), None
    )
    if instruction:
        flags.append(_flag("hidden_instruction", instruction.group()))
    elif (instruction := INSTRUCTIONS.search(extracted)):
        flags.append(_flag("suspicious_instruction", instruction.group()))

    trusted = trusted_bank_details or {}
    for kind, pattern in BANK_PATTERNS.items():
        values = {_normalized(m.group(1)) for m in re.finditer(pattern, extracted, re.I)}
        if trusted.get(kind):
            if values - {_normalized(trusted[kind])}:
                flags.append(_flag("bank_detail_change", f"PDF {kind} differs from trusted vendor record"))
        elif values:
            flags.append(_flag("unverified_bank_details", f"PDF contains {kind} without a trusted value"))
    return {"extracted_text": extracted, "red_flags": flags}


if __name__ == "__main__":
    print(json.dumps(inspect_pdf(sys.argv[1], json.loads(Path(sys.argv[2]).read_text()))))
