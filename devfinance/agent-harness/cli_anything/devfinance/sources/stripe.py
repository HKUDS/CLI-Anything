"""Revenue from cli-anything-stripe: list-price MRR per currency (estimate)."""

from __future__ import annotations

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import minor_to_decimal

NAME = "stripe"
EXE = "cli-anything-stripe"


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ["report", "mrr"])
    return [Line(NAME, "revenue", month, "MRR", minor_to_decimal(minor, cur), cur, True)
            for cur, minor in sorted((out.get("mrr") or {}).items())]
