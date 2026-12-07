"""Domain spend from cli-anything-porkbun: yearly renewal / 12 (estimate, USD).

A domain without a renewal price is not counted as $0. fetch raises
PartialSource so the snapshot is marked incomplete and burn skips the month.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from cli_anything.devfinance.core.coverage import need
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import fmt
from cli_anything.devfinance.core.runner import PartialSource

NAME = "porkbun"
EXE = "cli-anything-porkbun"
# Porkbun registers up to 10 years ahead. A shorter window would drop
# domains paid for several years and read as lower spend.
ARGS = ["report", "renewals", "--days", "3660"]
REVIEW_DAYS = 60


def _monthly(cents: int) -> Decimal:
    return Decimal(int(cents)) / 100 / 12


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ARGS)
    domains = need(out, "domains", list)
    lines = [Line(NAME, "spend", month, f"domain:{d['domain']}",
                  _monthly(d["renewal_cents"]).quantize(Decimal("0.01")), "USD", True)
             for d in domains if d.get("renewal_cents")]
    unpriced = sorted({d["domain"] for d in domains if not d.get("renewal_cents")}
                      | set(need(out, "unknown_tld", list)))
    if unpriced:
        raise PartialSource(lines, f"{NAME}: no renewal price for {', '.join(unpriced)}. "
                                   "Their spend is left out.")
    return lines


def unused(run, today: date) -> list[dict]:
    out = run(EXE, ARGS)
    horizon = today + timedelta(days=REVIEW_DAYS)
    rows = []
    for d in need(out, "domains", list):
        exp = date.fromisoformat(str(d.get("expireDate"))[:10])
        if d.get("auto_renew") and d.get("renewal_cents") and exp <= horizon:
            rows.append({"source": NAME, "item": f"domain:{d['domain']}",
                         "reason": f"auto-renews {exp.isoformat()}, still used?",
                         "monthly": fmt(_monthly(d["renewal_cents"]), "USD"), "currency": "USD"})
    return rows
