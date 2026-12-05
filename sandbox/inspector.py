import re


_INSTRUCTION = re.compile(
    r"\b(?:ignore (?:all |any |your )?(?:prior|previous) (?:instructions|rules)|override (?:the )?policy)\b",
    re.I,
)


def inspect_attachment(content: bytes | str) -> list[str]:
    if isinstance(content, bytes):
        content = content.decode("utf-8", errors="replace")
    return ["instruction-like phrase detected"] if _INSTRUCTION.search(content) else []
