"""Billed spend from cli-anything-openai-billing: OpenAI org costs (line item x project)."""

from __future__ import annotations

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.sources import _spend

NAME = "openai"
EXE = "cli-anything-openai-billing"


def fetch(run, month: str) -> list[Line]:
    return _spend.fetch(NAME, EXE, run, month)
