"""Server spend from cli-anything-hetzner: monthly price per server (upper bound, estimate)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from cli_anything.devfinance.core.model import Line

NAME = "hetzner"
EXE = "cli-anything-hetzner"


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ["report", "cost"])
    cur = out.get("currency") or "EUR"
    return [Line(NAME, "spend", month, f"server:{s['name']}", Decimal(s["monthly_gross"]), cur, True)
            for s in out.get("servers") or []]


def unused(run, today: date) -> list[dict]:
    out = run(EXE, ["report", "cost"])
    cur = out.get("currency") or "EUR"
    return [{"source": NAME, "item": f"server:{s['name']}", "reason": "powered off, still billed",
             "monthly": s["monthly_gross"], "currency": cur}
            for s in out.get("off_but_billed") or []]
