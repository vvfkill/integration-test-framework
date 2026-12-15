"""Маскирование распространённых секретов при выдаче результатов и отчётов."""

import re

SENSITIVE = re.compile(
    r"password|passwd|secret|token|authorization|cookie|api.?key|credential|dsn|private.?key|session.?id",
    re.IGNORECASE,
)
VALUE = re.compile(
    r"(?i)(?:bearer|basic)\s+\S+|(?:postgres(?:ql)?|https?)://[^\s/]*:[^\s/]*@\S+"
    r"|(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S+"
    r"|eyJ[\w-]+\.[\w-]+\.[\w-]+"
)


def redact(value):
    if isinstance(value, dict):
        return {k: "[скрыто]" if SENSITIVE.search(k) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return VALUE.sub("[скрыто]", value)
    return value
