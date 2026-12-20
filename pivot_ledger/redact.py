"""Fail-closed redaction before any ledger persistence."""

from __future__ import annotations

import json
import re
from typing import Any

MAX_SUMMARY_CHARS = 500
MAX_TEXT_CHARS = 4000
MAX_JSON_CHARS = 16000
_REDACTED = "[REDACTED]"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.I)),
    ("authorization", re.compile(r"\bauthorization\s*[:=]\s*\S+", re.I)),
    ("api_key", re.compile(r"\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|client[_-]?secret)\s*[:=]\s*\S+", re.I)),
    ("password", re.compile(r"\b(?:password|passwd|pwd|otp|验证码)\s*[:=]\s*\S+", re.I)),
    ("cookie", re.compile(r"\bcookie\s*[:=]\s*\S+", re.I)),
    ("sk_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("gh_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("env_block", re.compile(r"^[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]+[ \t]*=[ \t]*\S[^\r\n]*(?:\r?\n[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]+[ \t]*=[ \t]*\S[^\r\n]*){2,}", re.M)),
    ("source_file", re.compile(r"<\?php|^\s*(?:import|from)\s+[A-Za-z_][\w.]*\s+import\b|^\s*def\s+\w+\s*\(", re.M)),
)

_SENSITIVE_KEYS = re.compile(
    r"(?:password|passwd|secret|token|api[_-]?key|credential|private[_-]?key|authorization|cookie|otp)",
    re.I,
)


class RedactionError(ValueError):
    """Fail-closed redaction error; caller must abort transaction."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"redaction_failed:{reason}")
        self.reason = reason


def has_credential(value: str) -> bool:
    """True when any credential pattern matches. Unlike `redact_text` it neither rewrites nor rejects on
    `source_file`, so it can check a document that legitimately quotes code (ADR-0006 skill text)."""
    return any(pattern.search(value) for _name, pattern in _PATTERNS if _name != "source_file")


def redact_text(value: str, *, field: str = "text", max_chars: int = MAX_TEXT_CHARS) -> str:
    if not _PATTERNS or len(_PATTERNS) < 10:
        raise RedactionError("rules_missing")
    if not isinstance(value, str):
        raise RedactionError(f"{field}:not_a_string")
    if len(value) > max_chars:
        raise RedactionError(f"{field}:too_long")
    for name, pattern in _PATTERNS:
        if pattern.search(value):
            if name in {"private_key", "env_block", "source_file", "aws_key"}:
                raise RedactionError(f"{field}:{name}")
            value = pattern.sub(_REDACTED, value)
    return value


def redact_summary(value: str, *, field: str = "summary") -> str:
    return redact_text(value, field=field, max_chars=MAX_SUMMARY_CHARS)


def redact_json(value: Any, *, field: str = "payload") -> Any:
    if isinstance(value, str):
        return redact_text(value, field=field)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, list):
        if len(value) > 512:
            raise RedactionError(f"{field}:list_too_long")
        return [redact_json(item, field=field) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str) or len(k) > 128:
                raise RedactionError(f"{field}:invalid_key")
            if _SENSITIVE_KEYS.search(k) and isinstance(v, str) and v:
                out[k] = redact_text(v, field=f"{field}.{k}")
            else:
                out[k] = redact_json(v, field=f"{field}.{k}")
        return out
    raise RedactionError(f"{field}:unsupported_type:{type(value).__name__}")


def redact_payload(value: Any, *, field: str = "payload", max_chars: int = MAX_JSON_CHARS) -> Any:
    cleaned = redact_json(value, field=field)
    encoded = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    if len(encoded) > max_chars:
        raise RedactionError(f"{field}:serialized_too_long:{len(encoded)}>{max_chars}")
    return cleaned
