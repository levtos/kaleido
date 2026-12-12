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


class InvalidPrismaCredentials(ValueError):
    pass


class PluginOption(BaseModel):
    id: str
    source: str = Field(repr=False)
    version: str
    configuration: str = Field(default="{}", repr=False)


class OwnerOption(BaseModel):
    entity: str = Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")
    owner: str = Field(pattern=r"^(legacy|keiner|kaleido:[a-z][a-z0-9_]{0,40})$")
    only_on: bool = False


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
    prisma_token: SecretStr = SecretStr("")
    prisma_installation_id: SecretStr = SecretStr("")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    plugins: tuple[PluginOption, ...] = ()
    authority: tuple[OwnerOption, ...] = ()
    ha_url: str = Field(default="ws://supervisor/core/websocket", repr=False)
    ha_token: SecretStr = SecretStr("")
    plugin_directory: Path = Path("/data/plugins")

    @field_validator(
        "prisma_url",
        "prisma_token",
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

    def ownership(self) -> Authority:
        owners = {entry.entity: entry.owner for entry in self.authority}
        if len(owners) != len(self.authority):
            raise ValueError("Duplicate authority entry")
        if sum(owner.startswith("kaleido:") for owner in owners.values()) > 1:
            raise ValueError("E0 supports one Kaleido test entity")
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
                PluginSpec(option.id, option.source, option.version, configuration)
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

    def secrets(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                (
                    self.prisma_admin_token.get_secret_value(),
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
            and self.prisma_token
            and self.prisma_installation_id
            and self.postgres_password
            and self.ha_token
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
