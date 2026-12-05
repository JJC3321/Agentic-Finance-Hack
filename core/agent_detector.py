import re

_AGENT_UA_PATTERN = re.compile(
    r"(?:openai[-_ ]?operator|claude|anthropic|computer[-_ ]?use|playwright|puppeteer"
    r"|selenium|headlesschrome|python-requests|httpx|curl/|autogpt|shopbot"
    r"|shopping[-_ ]?agent|langchain|browser[-_ ]?use|agent/|bot/)",
    re.I,
)

FAST_CHECKOUT_THRESHOLD_MS = 1500
DETECTION_THRESHOLD = 0.5


def detect_agent_checkout(
    *,
    user_agent: str | None = None,
    checkout_latency_ms: int | None = None,
    headless_browser: bool = False,
    automation_headers: list[str] | None = None,
    agent_detected: bool | None = None,
) -> dict:
    """Deterministic merchant-side AI shopping agent detector."""
    if agent_detected is False:
        return {"agent_detected": False, "agent_confidence": 0.0, "agent_signals": []}

    score = 0.0
    signals: list[str] = []

    if user_agent and _AGENT_UA_PATTERN.search(user_agent):
        score += 0.55
        signals.append(f"user_agent:{user_agent.strip()[:80]}")

    if headless_browser:
        score += 0.35
        signals.append("headless_browser")

    if checkout_latency_ms is not None and checkout_latency_ms < FAST_CHECKOUT_THRESHOLD_MS:
        score += 0.35
        signals.append(f"fast_checkout:{checkout_latency_ms}ms")

    for hdr in (automation_headers or []):
        cleaned = hdr.strip()
        if cleaned:
            score += 0.30
            signals.append(f"automation_header:{cleaned[:80]}")

    if agent_detected is True:
        score = max(score, 0.90)
        if not signals:
            signals.append("explicit_agent_flag")

    confidence = round(min(score, 0.99), 2)
    detected = confidence >= DETECTION_THRESHOLD
    return {
        "agent_detected": detected,
        "agent_confidence": confidence,
        "agent_signals": signals,
    }
