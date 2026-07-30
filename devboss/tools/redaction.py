import re

SENSITIVE_LINE_MARKERS = [
    "API_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PRIVATE_KEY",
    "DATABASE_URL",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "FIREBASE",
    "VERCEL_TOKEN",
]

TOKEN_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]{16,}"),
]


def redact_sensitive_text(text: str) -> str:
    """Best-effort redaction before storing local memory artifacts."""
    if not text:
        return ""

    redacted_lines = []
    for line in text.splitlines():
        upper = line.upper()
        if any(marker in upper for marker in SENSITIVE_LINE_MARKERS):
            redacted_lines.append("[REDACTED SENSITIVE LINE]")
            continue

        redacted = line
        for pattern in TOKEN_PATTERNS:
            redacted = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + "[REDACTED]", redacted)
        redacted_lines.append(redacted)

    return "\n".join(redacted_lines)
