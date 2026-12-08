"""Billed spend from cli-anything-vercel: Vercel billed charges (SKU x project), LA-time months."""

from __future__ import annotations

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.sources import _spend

NAME = "vercel"
EXE = "cli-anything-vercel"


def fetch(run, month: str) -> list[Line]:
    return _spend.fetch(NAME, EXE, run, month)
