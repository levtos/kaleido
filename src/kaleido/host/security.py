"""Keep configured secrets out of diagnostics and presentation."""

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import JsonValue

from kaleido.adapters.prisma import PrismaReason
from kaleido.adapters.prisma_events import EventReason
from kaleido.adapters.prisma_targets import TargetReason
from kaleido.host.diagnostics import StartupReason

MASK = "[REDACTED]"
PRIVATE_KEYS = {
    "password",
    "token",
    "authorization",
    "installation_id",
    "api_key",
    "secret",
    "credential",
    "cookie",
    "private_key",
}


@dataclass(frozen=True, repr=False)
class Redactor:
    values: tuple[str, ...] = ()

    def clean(self, value: JsonValue) -> JsonValue:
        if isinstance(value, str):
            for secret in self.values:
                if secret:
                    value = value.replace(secret, MASK)
            return value
        if isinstance(value, list):
            return [self.clean(item) for item in value]
        if isinstance(value, dict):
            return {
                str(self.clean(key)): MASK
                if any(private in key.lower() for private in PRIVATE_KEYS)
                else self.clean(item)
                for key, item in value.items()
            }
        return value


class JsonLog(logging.Formatter):
    def __init__(self, redactor: Redactor) -> None:
        super().__init__()
        self.redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        # External libraries may embed request headers or credentials in exception text.
        event = (
            record.getMessage()
            if record.name.startswith("kaleido.")
            else "External event"
        )
        data: dict[str, JsonValue] = {
            "at": str(self.redactor.clean(datetime.now(UTC).isoformat())),
            "level": str(self.redactor.clean(record.levelname)),
            "event": str(self.redactor.clean(event)),
        }
        reason = getattr(record, "reason", None)
        if record.name.startswith("kaleido.") and isinstance(
            reason, (StartupReason, PrismaReason, TargetReason, EventReason)
        ):
            data["reason"] = reason
            attempts = getattr(record, "attempts", None)
            if not isinstance(reason, StartupReason) and type(attempts) is int:
                data["attempts"] = attempts
        return json.dumps(data)
