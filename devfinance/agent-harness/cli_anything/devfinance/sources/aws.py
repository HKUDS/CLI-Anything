"""Billed spend from cli-anything-aws-cost: AWS Cost Explorer (service x project tag), $0.01 per uncached request, the harness caps and caches."""

from __future__ import annotations

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.sources import _spend

NAME = "aws"
EXE = "cli-anything-aws-cost"


def fetch(run, month: str) -> list[Line]:
    return _spend.fetch(NAME, EXE, run, month)
