"""Require the JSON boolean true on every MCP mutation."""

from typing import Annotated, Literal

from pydantic import BeforeValidator


def _confirmed(value: object) -> object:
    if value is not True:
        raise ValueError("An explicit request is required")
    return value


ExplicitRequest = Annotated[Literal[True], BeforeValidator(_confirmed)]
