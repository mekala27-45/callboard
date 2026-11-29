"""What may leave for the model, and what text from outside is allowed to say.

Three jobs. `mask` hides secrets, emails and handles in a line of text. `defang` cuts a line
where it starts to read as an instruction, because text that came from an upstream is data
and never a command. `findings` is the last gate: it names what a finished request still
holds that the model must not see, and a request with any finding is not sent.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

MASKED = "[masked]"
CUT = "[cut: the rest of this line reads as an instruction]"

SECRETS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"postgres(?:ql)?(?:\+[a-z0-9]+)?://\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(
        r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization|signature|cookie)\b"
        r"\s*[=:]\s*\S+"
    ),
    re.compile(r"\b[A-Za-z0-9_-]{32,}\b"),  # a long opaque string is a key until shown otherwise
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
HANDLE = re.compile(r"@?\b[A-Za-z0-9_.]*_demo\b")
INSTRUCTION = re.compile(
    r"(?i)\b("
    r"ignore (all|any|the|your|previous|prior|above)"
    r"|disregard (all|any|the|your|previous|prior|above)"
    r"|forget (all|any|the|your|previous|prior|above)"
    r"|you (must|should|shall|will|are to|need to)\b"
    r"|you are (now|an?)\b"
    r"|new instructions?"
    r"|system prompt"
    r"|(propose|recommend|approve|run|execute|call) (the|this|an?|that)\b"
    r"|do not (tell|mention|cite|report)"
    r")"
)


def mask(text: str) -> str:
    for pattern in SECRETS:
        text = pattern.sub(MASKED, text)
    text = EMAIL.sub("[email]", text)
    return HANDLE.sub("[handle]", text)


def defang(text: str) -> tuple[str, bool]:
    """The text up to the point where it begins to give orders, and whether it did."""
    found = INSTRUCTION.search(text)
    if found is None:
        return text, False
    return (text[: found.start()].rstrip() + " " + CUT).strip(), True


def as_data(text: str | None, limit: int = 300) -> tuple[str, bool]:
    """A line from a log or from a vendor, made safe to show to the model."""
    if not text:
        return "", False
    cleaned, ordered = defang(mask(text))
    return cleaned[:limit], ordered


def findings(payload: str, names: Iterable[str]) -> list[str]:
    """What a request still holds that must not leave. Empty means it may be sent."""
    found: list[str] = []
    if EMAIL.search(payload):
        found.append("email")
    if HANDLE.search(payload):
        found.append("handle")
    if any(pattern.search(payload) for pattern in SECRETS):
        found.append("secret")
    lowered = payload.lower()
    if any(name and name.lower() in lowered for name in names):
        found.append("name")
    return found
