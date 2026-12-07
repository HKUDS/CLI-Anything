"""Decimal helpers. Stripe minor-unit table: https://docs.stripe.com/currencies

ISK and UGX are not zero-decimal in the API: Stripe sends them x100 (special cases).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

ZERO_DECIMAL = {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga",
                "pyg", "rwf", "vnd", "vuv", "xaf", "xof", "xpf"}
THREE_DECIMAL = {"bhd", "jod", "kwd", "omr", "tnd"}


def places(currency: str) -> int:
    cur = currency.lower()
    return 0 if cur in ZERO_DECIMAL else 3 if cur in THREE_DECIMAL else 2


def minor_to_decimal(minor: int, currency: str) -> Decimal:
    return Decimal(int(minor)).scaleb(-places(currency))


def fmt(value: Decimal, currency: str) -> str:
    """Amount as a string with the currency's own decimals (KWD 3, JPY 0, USD 2)."""
    return str(Decimal(value).quantize(Decimal(1).scaleb(-places(currency)), rounding=ROUND_HALF_UP))


def d2(value: Decimal) -> str:
    return fmt(value, "usd")
