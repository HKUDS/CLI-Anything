"""Convert between human amounts ("9.99") and Stripe minor units (999).

Stripe stores amounts as integers in the currency's smallest unit.
Most currencies use 2 decimals. Some use 0 (JPY, VND) or 3 (KWD).
Source: https://docs.stripe.com/currencies
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

ZERO_DECIMAL = {
    "bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga",
    "pyg", "rwf", "ugx", "vnd", "vuv", "xaf", "xof", "xpf",
}
THREE_DECIMAL = {"bhd", "jod", "kwd", "omr", "tnd"}


def exponent(currency: str) -> int:
    cur = currency.lower()
    if cur in ZERO_DECIMAL:
        return 0
    if cur in THREE_DECIMAL:
        return 3
    return 2


def to_minor(amount: str, currency: str) -> int:
    """'9.99' usd -> 999. Rejects bad input instead of rounding."""
    try:
        value = Decimal(str(amount).strip())
    except InvalidOperation:
        raise ValueError(f"Not a number: {amount!r}") from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f"Amount must be greater than 0, got {amount!r}")
    exp = exponent(currency)
    minor = value * (Decimal(10) ** exp)
    if minor != minor.to_integral_value():
        raise ValueError(
            f"{currency.upper()} allows {exp} decimal places, got {amount!r}"
        )
    return int(minor)


def format_minor(minor: int, currency: str) -> str:
    """999 usd -> '9.99 USD'."""
    exp = exponent(currency)
    value = Decimal(minor) / (Decimal(10) ** exp)
    return f"{value:.{exp}f} {currency.upper()}"
