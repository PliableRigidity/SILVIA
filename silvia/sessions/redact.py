"""What is kept out of stored sessions.

Sessions are plain local files, but they are still copies of what the model
saw: command output, file contents, web pages. Before anything is written,
text goes through ``clean``: recognisable secrets (private keys, API tokens,
``password=...`` style assignments) are replaced with ``[redacted]``, and tool
output is clipped. The model's context in the live session is not changed.
"""
from __future__ import annotations

import re
from typing import Any

TOOL_TEXT_CHARS = 4000    # tool output kept per call (the model's history keeps 600)

_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
                re.S), "[redacted private key]"),
    (re.compile(r"\b(sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,})"), "[redacted]"),        # OpenAI/Anthropic style
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})"), "[redacted]"),
    (re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), "[redacted]"),                     # AWS access key id
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[redacted]"),                  # Slack
    (re.compile(r"\bhf_[A-Za-z0-9]{30,}"), "[redacted]"),                           # Hugging Face
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "[redacted]"),                       # Google API key
    (re.compile(r"(?i)\b(authorization\s*:\s*(?:bearer|basic|token)\s+)[^\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(?i)\b((?:[a-z0-9_]*_)?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key"
                r"|private[_-]?key|client[_-]?secret)\b[\"']?\s*[:=]\s*[\"']?)([^\s\"',;]{4,})"),
     r"\1[redacted]"),
]


def redact(text: str) -> str:
    if not text:
        return text
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


def clip(text: str, limit: int = TOOL_TEXT_CHARS) -> str:
    if text and len(text) > limit:
        return text[:limit] + f"\n[... {len(text) - limit:,} more characters not stored]"
    return text


def clean(text: str, limit: int | None = None) -> str:
    text = redact(text or "")
    return clip(text, limit) if limit else text


# Argument names whose value is a secret: password, db_password, api_key,
# ACCESS_TOKEN, client_secret, authorization ... (not "author" or "max_tokens").
_SECRET_KEY = re.compile(r"(?i)^(?:[a-z0-9]+[_-])*(?:password|passwd|pwd|secret|token|api[_-]?key"
                         r"|access[_-]?key|private[_-]?key|credentials?|authorization)$")


def clean_value(v: Any) -> Any:
    """Redact strings inside tool arguments (nested dicts and lists too); a
    value stored under a key named like a secret is dropped entirely."""
    if isinstance(v, str):
        return redact(v)
    if isinstance(v, dict):
        return {k: "[redacted]" if isinstance(x, str) and x and _SECRET_KEY.search(str(k))
                else clean_value(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clean_value(x) for x in v]
    return v
