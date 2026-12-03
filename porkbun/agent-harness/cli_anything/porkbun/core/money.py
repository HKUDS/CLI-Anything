"""USD dollars <-> cents. Porkbun quotes prices as dollar strings ("9.73")
and takes `cost` as integer cents (973)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def to_cents(amount: str) -> int:
    try:
        value = Decimal(str(amount).strip())
    except InvalidOperation:
        raise ValueError(f"Not a number: {amount!r}") from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f"Amount must be greater than 0, got {amount!r}")
    cents = value * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"USD allows 2 decimal places, got {amount!r}")
    return int(cents)


def fmt_cents(cents: int) -> str:
    return f"{Decimal(cents) / 100:.2f} USD"
