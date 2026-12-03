"""Domain spend from cli-anything-porkbun: yearly renewal / 12 (estimate, USD)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import d2

NAME = "porkbun"
EXE = "cli-anything-porkbun"
ARGS = ["report", "renewals", "--days", "365"]
REVIEW_DAYS = 60


def _monthly(cents: int) -> Decimal:
    return Decimal(int(cents)) / 100 / 12


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ARGS)
    return [Line(NAME, "spend", month, f"domain:{d['domain']}",
                 _monthly(d["renewal_cents"]).quantize(Decimal("0.01")), "USD", True)
            for d in out.get("domains") or [] if d.get("renewal_cents")]


def unused(run, today: date) -> list[dict]:
    out = run(EXE, ARGS)
    horizon = today + timedelta(days=REVIEW_DAYS)
    rows = []
    for d in out.get("domains") or []:
        exp = date.fromisoformat(str(d.get("expireDate"))[:10])
        if d.get("auto_renew") and d.get("renewal_cents") and exp <= horizon:
            rows.append({"source": NAME, "item": f"domain:{d['domain']}",
                         "reason": f"auto-renews {exp.isoformat()}, still used?",
                         "monthly": d2(_monthly(d["renewal_cents"])), "currency": "USD"})
    return rows
