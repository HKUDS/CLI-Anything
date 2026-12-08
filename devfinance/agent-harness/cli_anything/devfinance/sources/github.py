"""Billed spend from cli-anything-github-billing: net usage (SKU x repo).

Needs config "github": {"org": "name"} or {"user": "name"}.
"""

from __future__ import annotations

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.runner import SourceError
from cli_anything.devfinance.sources import _spend

NAME = "github"
EXE = "cli-anything-github-billing"


def fetch(run, month: str, account: dict | None = None) -> list[Line]:
    if not account:
        raise SourceError(EXE, 'set "github": {"org": "name"} or {"user": "name"} in config.json')
    (kind, name), = account.items()
    return _spend.fetch(NAME, EXE, run, month, [f"--{kind}", name])
