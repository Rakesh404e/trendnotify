"""Reusable safeguards that remove secret-like values from normal data paths."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "<redacted>"
_SENSITIVE = (
    "authorization", "credential", "password", "secret", "token", "api_key",
    "apikey", "cookie", "private_key",
)
_ASSIGNMENT = re.compile(
    r"(?i)\b(authorization|credential|password|secret|token|api[_-]?key|cookie)"
    r"\s*([:=])\s*([^\s,;]+)"
)


def is_sensitive_key(key: object) -> bool:
    normalized = str(key).casefold().replace("-", "_")
    return any(item in normalized for item in _SENSITIVE)


def redact_text(value: str) -> str:
    """Redact credential assignment fragments without changing ordinary text."""
    return _ASSIGNMENT.sub(lambda match: f"{match.group(1)}{match.group(2)}{REDACTED}", value)


def redact_value(value: Any) -> Any:
    """Return a recursively sanitized, serializable representation."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, BaseException):
        return f"<{type(value).__name__}>"
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if is_sensitive_key(key) else redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [redact_value(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return REDACTED
    return value
