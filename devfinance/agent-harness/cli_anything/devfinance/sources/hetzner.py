"""Server spend from cli-anything-hetzner: monthly price per server (upper bound, estimate)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from cli_anything.devfinance.core.coverage import need
from cli_anything.devfinance.core.model import Line

NAME = "hetzner"
EXE = "cli-anything-hetzner"


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ["report", "cost"])
    cur = need(out, "currency", str)
    # Keyed by id, not name: a rename must not look like a new server to the ledger.
    return [Line(NAME, "spend", month, f"server:{s['id']}", Decimal(s["monthly_gross"]), cur, True,
                 _label(s))
            for s in need(out, "servers", list)]


def _label(server: dict) -> str | None:
    """Hetzner label `project` (#794 adds labels to report cost rows)."""
    labels = server.get("labels")
    p = labels.get("project") if isinstance(labels, dict) else None
    return p if isinstance(p, str) and p else None


def unused(run, today: date) -> list[dict]:
    out = run(EXE, ["report", "cost"])
    cur = need(out, "currency", str)
    return [{"source": NAME, "item": f"server:{s['id']}", "name": s["name"],
             "reason": "powered off, still billed",
             "monthly": s["monthly_gross"], "currency": cur}
            for s in need(out, "off_but_billed", list)]
