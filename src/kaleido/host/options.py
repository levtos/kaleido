from __future__ import annotations

import json
import os
import unicodedata
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator

from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec
from kaleido.core.worker_memory import (
    DEFAULT_MEMORY_MIB,
    MAX_MEMORY_MIB,
    MIN_MEMORY_MIB,
)


class InvalidPrismaCredentials(ValueError):
    pass


class PluginOption(BaseModel):
    id: str
    source: str = Field(repr=False)
    version: str
    configuration: str = Field(default="{}", repr=False)
    memory_limit_mib: int = Field(
        default=DEFAULT_MEMORY_MIB, ge=MIN_MEMORY_MIB, le=MAX_MEMORY_MIB, strict=True
    )


class ColorOption(BaseModel):
    plugin: str
    source: str
    entity: str = Field(repr=False)


class OwnerOption(BaseModel):
    entity: str = Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")
    owner: str = Field(pattern=r"^(legacy|keiner|kaleido:[a-z][a-z0-9_]{0,40})$")
    only_on: bool = False
    registry_id: str | None = Field(default=None, min_length=1, max_length=128)


class Options(BaseModel):
    postgres_host: str = Field(default="", repr=False)
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_database: str = "kaleido"
    postgres_user: str = Field(default="kaleido", repr=False)
    postgres_password: SecretStr = SecretStr("")
    postgres_sslmode: Literal["disable", "require", "verify-full"] = "require"
    postgres_ca: str = Field(default="", repr=False)
    prisma_url: str = Field(default="", repr=False)
    prisma_admin_token: SecretStr = SecretStr("")
    prisma_target_read_token: SecretStr = SecretStr("")
    prisma_token: SecretStr = SecretStr("")
    prisma_installation_id: SecretStr = SecretStr("")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    dispatch_min_interval_ms: int = Field(default=300, ge=100, le=10000, strict=True)
    dispatch_max_per_second: int = Field(default=20, ge=1, le=50, strict=True)
    plugins: tuple[PluginOption, ...] = ()
    color_sources: tuple[ColorOption, ...] = Field(default=(), repr=False)
    authority: tuple[OwnerOption, ...] = ()
    ha_connection: str = Field(default="", pattern=r"^[a-z0-9_]*$", max_length=128)
    ha_url: str = Field(default="ws://supervisor/core/websocket", repr=False)
    ha_token: SecretStr = SecretStr("")
    plugin_directory: Path = Path("/data/plugins")
    mcp_enabled: bool = False
    mcp_read_token: SecretStr = SecretStr("")

    @field_validator("mcp_enabled", mode="before")
    @classmethod
    def enable_only_explicitly(cls, value: object) -> bool:
        return value is True

    @field_validator("mcp_read_token", mode="before")
    @classmethod
    def optional_read_key(cls, value: object) -> object:
        return value if isinstance(value, (str, SecretStr)) else SecretStr("")

    @field_validator(
        "prisma_url",
        "prisma_token",
        "prisma_target_read_token",
        "prisma_installation_id",
        "postgres_host",
        "postgres_port",
        "postgres_database",
        "postgres_user",
        "postgres_password",
        "postgres_sslmode",
        "postgres_ca",
        mode="before",
    )
    @classmethod
    def trim_connector_option(cls, value: object) -> object:
        if isinstance(value, SecretStr):
            return SecretStr(value.get_secret_value().strip())
        return value.strip() if isinstance(value, str) else value

    @classmethod
    def load(cls, file: Path = Path("/data/options.json")) -> Options:
        try:
            values = json.loads(file.read_bytes()) if file.exists() else {}
            if "ha_token" not in values:
                values["ha_token"] = os.environ.get("SUPERVISOR_TOKEN", "")
            return cls.model_validate(values)
        except ValueError, OSError, TypeError:
            raise ValueError("Invalid app options") from None

    def color_bindings(self) -> dict[tuple[str, str], str]:
        # A broken optional source must never affect the sending path.
        pins = {entry.entity for entry in self.authority}
        bindings: dict[tuple[str, str], str] = {}
        ambiguous = set()
        for row in self.color_sources:
            key = row.plugin, row.source
            if key in bindings:
                ambiguous.add(key)
            if row.entity.startswith("sensor.") and row.entity not in pins:
                bindings[key] = row.entity
        return {k: v for k, v in bindings.items() if k not in ambiguous}

    def ownership(self) -> Authority:
        owners = {entry.entity: entry.owner for entry in self.authority}
        if len(owners) != len(self.authority):
            raise ValueError("Duplicate authority entry")
        active = [row for row in self.authority if row.owner.startswith("kaleido:")]
        if len(active) > 1 and (
            any(not entry.registry_id for entry in active)
            or len({entry.registry_id for entry in active}) != len(active)
        ):
            raise ValueError("Multiple targets require explicit registry identities")
        return Authority(
            owners, frozenset(entry.entity for entry in self.authority if entry.only_on)
        )

    def plugin_specs(self) -> list[PluginSpec]:
        result = []
        for option in self.plugins:
            try:
                configuration = json.loads(option.configuration)
                if not isinstance(configuration, dict):
                    raise ValueError
            except ValueError:
                raise ValueError("Invalid plugin configuration JSON") from None
            result.append(
                PluginSpec(
                    option.id,
                    option.source,
                    option.version,
                    configuration,
                    option.memory_limit_mib,
                )
            )
        return result

    def prisma_configured(self) -> bool:
        try:
            url = urlsplit(self.prisma_url)
            return bool(
                url.scheme in ("http", "https")
                and url.hostname
                and url.username is None
                and not url.query
                and not url.fragment
                and self.prisma_token
                and self.prisma_installation_id
            )
        except ValueError:
            return False

    def target_token(self) -> str:
        """The narrow key for lamp targets. Prisma 1.3.0 only knows the admin key."""
        return (
            self.prisma_target_read_token.get_secret_value()
            or self.prisma_admin_token.get_secret_value()
        )

    def secrets(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                (
                    value.get_secret_value()
                    for value in self.__dict__.values()
                    if isinstance(value, SecretStr) and value.get_secret_value()
                ),
                key=len,
                reverse=True,
            )
        )

    def connector_secrets(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                (
                    self.postgres_password.get_secret_value(),
                    self.prisma_token.get_secret_value(),
                    self.prisma_installation_id.get_secret_value(),
                    self.ha_token.get_secret_value(),
                ),
                key=len,
                reverse=True,
            )
        )

    def connectors_configured(self) -> bool:
        for credential in (self.prisma_token, self.prisma_installation_id):
            if any(
                char.isspace() or unicodedata.category(char).startswith("C")
                for char in credential.get_secret_value()
            ):
                raise InvalidPrismaCredentials(
                    "Prisma credentials contain invalid characters"
                )
        if not (
            self.postgres_host
            and self.postgres_database
            and self.postgres_user
            and self.prisma_url
            and all(self.connector_secrets())
        ):
            return False
        if not self.prisma_configured():
            raise ValueError("Invalid Prisma URL")
        for url, schemes in (
            (self.prisma_url, {"http", "https"}),
            (self.ha_url, {"ws", "wss"}),
        ):
            parsed = urlsplit(url)
            if (
                parsed.scheme not in schemes
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("Invalid connector URL")
        return True
