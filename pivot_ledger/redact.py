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
    ("authorization", re.compile(r"\bauthorization\s*[:=]\s*(?:Bearer\s+)?\S+", re.I)),
    (
        "api_key",
        re.compile(r"\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|client[_-]?secret)\s*[:=]\s*\S+", re.I),
    ),
    ("password", re.compile(r"\b(?:password|passwd|pwd|otp|验证码)\s*[:=]\s*\S+", re.I)),
    ("cookie", re.compile(r"\bcookie\s*[:=]\s*\S+", re.I)),
    ("sk_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("gh_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("env_block", re.compile(r"^[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]+[ \t]*=[ \t]*\S[^\r\n]*"
                               r"(?:\r?\n[ \t]*(?:export[ \t]+)?[A-Z][A-Z0-9_]+[ \t]*=[ \t]*\S[^\r\n]*){2,}", re.M)),
    ("source_file", re.compile(r"<\?php|^\s*(?:import|from)\s+[A-Za-z_][\w.]*\s+import\b|^\s*def\s+\w+\s*\(", re.M)),
)
_REDACT_PATTERN = re.compile(
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"\bauthorization\s*[:=]\s*(?:Bearer\s+)?\S+|"
    r"\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|client[_-]?secret)\s*[:=]\s*\S+|"
    r"\b(?:password|passwd|pwd|otp|验证码)\s*[:=]\s*\S+|"
    r"\bcookie\s*[:=]\s*\S+|\bsk-[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b",
    re.I,
)
_PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----|(?:\r?\n|$))"
)
_AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_SENSITIVE_ENV_RE = re.compile(
    r"^([ \t]*(?:export[ \t]+)?[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASS|PWD|AUTH|COOKIE|CREDENTIAL|PRIVATE)[A-Z0-9_]*[ \t]*=[ \t]*)\S[^\r\n]*",
    re.I | re.M,
)
_FAST_MISS = object()
def _scrub_credentials(value: str) -> str:
    value = _PRIVATE_KEY_BLOCK_RE.sub(_REDACTED, value)
    value = _AWS_KEY_RE.sub(_REDACTED, value)
    value = _SENSITIVE_ENV_RE.sub(r"\1" + _REDACTED, value)
    return _REDACT_PATTERN.sub(_REDACTED, value)
class RedactionError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"redaction_failed:{reason}")
        self.reason = reason
    def prepend_field(self, field: str, key: str) -> None:
        if self.reason.startswith(field + ":"):
            self.reason = f"{field}.{key}{self.reason[len(field) :]}"
            self.args = (f"redaction_failed:{self.reason}",)
def has_credential(value: str) -> bool:
    return any(pattern.search(value) for _name, pattern in _PATTERNS if _name != "source_file")
def redact_text(value: str, *, field: str = "text", max_chars: int = MAX_TEXT_CHARS, allow_code: bool = False) -> str:
    if not _PATTERNS or len(_PATTERNS) < 10:
        raise RedactionError("rules_missing")
    if not isinstance(value, str):
        raise RedactionError(f"{field}:not_a_string")
    return _clean_string(value, field, max_chars, allow_code=allow_code)
def _clean_string(value: str, field: str, max_chars: int = MAX_TEXT_CHARS, *, allow_code: bool = False) -> str:
    if len(value) > max_chars:
        raise RedactionError(f"{field}:too_long")
    low = value.lower()
    if not any(token in low for token in ("=", "sk-", "akia", "pass", "token", "secret", "key", "bearer", "auth", "cookie", "pwd", "otp", "验证码", "begin", "gh", "<?php", "import ", "from ", "def ")):
        return value
    if allow_code:
        return _scrub_credentials(value)
    for (name, pattern) in _PATTERNS:
        if name not in {"private_key", "env_block", "source_file", "aws_key"}:
            continue
        if pattern.search(value):
            raise RedactionError(f"{field}:{name}")
    return _REDACT_PATTERN.sub(_REDACTED, value)
def redact_summary(value: str, *, field: str = "summary") -> str:
    return redact_text(value, field=field, max_chars=MAX_SUMMARY_CHARS)
def redact_json(value: Any, *, field: str = "payload", allow_code: bool = False, max_text_chars: int = MAX_TEXT_CHARS) -> Any:
    return _clean_json(value, field, allow_code=allow_code, max_text_chars=max_text_chars)[0]
def _clean_json(value: Any, field: str, *, allow_code: bool = False, max_text_chars: int = MAX_TEXT_CHARS) -> tuple[Any, int]:
    if isinstance(value, str):
        cleaned = _clean_string(value, field, max_text_chars, allow_code=allow_code)
        return cleaned, len(cleaned) * 2 + 2
    if value is None or isinstance(value, (bool, int, float)):
        return value, 24
    if isinstance(value, list):
        if len(value) > 512:
            raise RedactionError(f"{field}:list_too_long")
        out = []
        bound = 2
        for item in value:
            cleaned, item_bound = _clean_json(item, field, allow_code=allow_code, max_text_chars=max_text_chars)
            out.append(cleaned)
            bound += item_bound + 1
        return out, bound
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        bound = 2
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 128:
                raise RedactionError(f"{field}:invalid_key")
            try:
                if isinstance(item, str):
                    cleaned = _clean_string(item, field, max_text_chars, allow_code=allow_code)
                    item_bound = len(cleaned) * 2 + 2
                else:
                    cleaned, item_bound = _clean_json(item, field, allow_code=allow_code, max_text_chars=max_text_chars)
            except RedactionError as exc:
                exc.prepend_field(field, key)
                raise
            out[key] = cleaned
            bound += len(key) * 2 + 4 + item_bound
        return out, bound
    raise RedactionError(f"{field}:unsupported_type:{type(value).__name__}")
def redact_payload(value: Any, *, field: str = "payload", max_chars: int = MAX_JSON_CHARS, allow_code: bool = False, max_text_chars: int = MAX_TEXT_CHARS) -> Any:
    fast = _fast_clean_payload(value, max_chars) if max_text_chars == MAX_TEXT_CHARS else _FAST_MISS
    if fast is not _FAST_MISS:
        return fast
    cleaned, bound = _clean_json(value, field, allow_code=allow_code, max_text_chars=max_text_chars)
    if bound > max_chars:
        encoded = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        if len(encoded) <= max_chars:
            return cleaned
        raise RedactionError(f"{field}:serialized_too_long:{len(encoded)}>{max_chars}")
    return cleaned
def _fast_clean_payload(value: Any, max_chars: int) -> Any:
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return _FAST_MISS
    if len(encoded) > max_chars:
        return _FAST_MISS
    low = encoded.lower()
    if (
        "=" in low or "sk-" in low or "akia" in low or "pass" in low
        or "token" in low or "secret" in low or "key" in low
        or "bearer" in low or "auth" in low or "cookie" in low
        or "pwd" in low or "otp" in low or "验证码" in low
        or "begin" in low or any(token in low for token in ("ghp_", "gho_", "ghu_", "ghs_", "ghr_")) or "<?php" in low
        or "import " in low or "from " in low or "def " in low
    ):
        return _FAST_MISS
    if len(encoded) <= MAX_TEXT_CHARS:
        return value
    if not _fast_scan(value, len(encoded)):
        return _FAST_MISS
    return value
def _fast_scan(value: Any, encoded_length: int) -> bool:
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            if len(current) > 512:
                return False
            stack.extend(item for item in current if isinstance(item, (dict, list)))
            if any(not isinstance(item, (dict, list, str, type(None), bool, int, float)) for item in current):
                return False
            continue
        if isinstance(current, dict):
            for key, item in current.items():
                if not isinstance(key, str) or (encoded_length > 128 and len(key) > 128):
                    return False
                if isinstance(item, (dict, list)):
                    stack.append(item)
                elif isinstance(item, str):
                    if encoded_length > MAX_TEXT_CHARS and len(item) > MAX_TEXT_CHARS:
                        return False
                elif item is not None and not isinstance(item, (bool, int, float)):
                    return False
            continue
        if not isinstance(current, (str, type(None), bool, int, float)):
            return False
    return True
