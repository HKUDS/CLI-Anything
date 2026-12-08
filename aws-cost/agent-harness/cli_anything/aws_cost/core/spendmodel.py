"""The `spend month` output every #791 spend harness shares.

    {"month": "2026-11", "currency": "USD", "complete": true, "estimate": false,
     "total": "41.20",
     "lines": [{"item": "service:EC2", "amount": "30.10", "project": "myapp"}]}

- amount, total: decimal strings. Never float.
- total = sum of lines, exact.
- One line per (item, project). Vendor rows with the same pair are summed.
- One currency per output. Two currencies → error, never a mixed total.
- complete: month closed for SETTLE_DAYS and the vendor flags nothing as
  estimated. estimate = not complete.

Same file in every spend harness. No imports between harness packages.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
# Vendors keep adding late usage for a day or two after a month ends. A month
# reads complete only once this many days have passed since it closed.
SETTLE_DAYS = 3


class SpendError(RuntimeError):
    """A vendor reply we can't turn into a full total. Never a partial sum."""

    def __init__(self, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def month_or_now(month: str | None, now: datetime) -> str:
    if month is None:
        return now.astimezone(timezone.utc).strftime("%Y-%m")
    if not MONTH.match(month):
        raise ValueError(f"--month must be YYYY-MM, got {month!r}")
    return month


def bounds(month: str, tz=timezone.utc) -> tuple[datetime, datetime]:
    """[start, end) of a calendar month in tz."""
    y, m = (int(x) for x in month.split("-"))
    start = datetime(y, m, 1, tzinfo=tz)
    end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=tz)
    return start, end


def settled(end: datetime, now: datetime) -> bool:
    return now >= end + timedelta(days=SETTLE_DAYS)


def dec(value, what: str) -> Decimal:
    """A vendor amount as Decimal. Missing, bool, NaN, text → SpendError."""
    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise SpendError(f"{what} is {value!r}, not a number")
    try:
        d = Decimal(value)
    except (InvalidOperation, ValueError):
        raise SpendError(f"{what} is {value!r}, not a number") from None
    if not d.is_finite():
        raise SpendError(f"{what} is {value!r}, not a finite number")
    return d


def text(value, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise SpendError(f"{what} is {value!r}, not a non-empty string")
    return value


def build(month: str, currency: str, rows, complete: bool, **extra) -> dict:
    """rows: (item, amount: Decimal, project | None, currency). Sums per
    (item, project). A reply with two currencies is refused."""
    acc: dict[tuple, Decimal] = {}
    currencies = set()
    for item, amount, project, cur in rows:
        currencies.add(cur.upper())
        key = (item, project)
        acc[key] = acc.get(key, Decimal(0)) + amount
    currencies.discard(currency.upper())
    if currencies:
        raise SpendError(f"reply mixes currencies: {', '.join(sorted(currencies | {currency.upper()}))}. "
                         "Refusing to add them up.")
    lines = [{"item": i, "amount": format(a, "f"), "project": p}
             for (i, p), a in sorted(acc.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))]
    total = sum(acc.values(), Decimal(0))
    return {"month": month, "currency": currency.upper(), "complete": complete,
            "estimate": not complete, "total": format(total, "f"), "lines": lines, **extra}
