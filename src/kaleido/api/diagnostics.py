"""Guard the presentation boundary even for older stored journal entries."""

import re
from typing import Any

# Host redaction runs before persistence and again when reading. Also cover
# plugin-specific credentials and old rows without exporting their raw values.
PRIVATE = re.compile(
    r"password|passwd|secret|token|authorization|credential|cookie|api[_-]?key|"
    r"private[_-]?key|installation[_-]?id|session[_-]?id",
    re.I,
)
EMBEDDED = re.compile(
    r"\b(?:bearer|basic)\s+\S+|://[^/\s]+@|"
    r"(?:password|secret|token|api[_-]?key)\s*[=:]|/api/hassio_ingress/",
    re.I,
)
MASK = "[REDACTED]"


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: MASK if PRIVATE.search(key) else redact(item)
            for key, item in value.items()
            if not EMBEDDED.search(key)
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and EMBEDDED.search(value):
        return MASK
    return value
