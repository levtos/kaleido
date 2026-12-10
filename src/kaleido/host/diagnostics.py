import ssl
from enum import StrEnum

import asyncpg


class StartupReason(StrEnum):
    DATABASE_UNREACHABLE = "database_unreachable"
    DATABASE_TLS = "database_tls"
    DATABASE_AUTH = "database_auth"
    DATABASE_MISSING = "database_missing"
    DATABASE_MIGRATION = "database_migration"
    PLUGIN_INSTALL = "plugin_install"
    PLUGIN_DATABASE = "plugin_database"
    OPTIONS_INVALID = "options_invalid"
    PRISMA_CREDENTIALS_INVALID = "prisma_credentials_invalid"
    CONNECTORS_NOT_CONFIGURED = "connectors_not_configured"


def connection_reason(error: Exception) -> StartupReason:
    if isinstance(error, ssl.SSLError):
        return StartupReason.DATABASE_TLS
    if isinstance(error, ConnectionError) and str(error).endswith(
        "rejected SSL upgrade"
    ):
        # asyncpg reports a server refusing the SSL request as a ConnectionError.
        return StartupReason.DATABASE_TLS
    if isinstance(error, asyncpg.InvalidCatalogNameError):
        return StartupReason.DATABASE_MISSING
    if isinstance(error, asyncpg.InvalidAuthorizationSpecificationError):
        # With password authentication PostgreSQL can deliberately hide missing roles.
        message = error.message or ""
        if message.startswith("role ") and message.endswith(" does not exist"):
            return StartupReason.DATABASE_MISSING
        return StartupReason.DATABASE_AUTH
    return StartupReason.DATABASE_UNREACHABLE
