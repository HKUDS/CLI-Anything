"""Decimal helpers. Stripe minor-unit table: https://docs.stripe.com/currencies

ISK and UGX are not zero-decimal in the API: Stripe sends them x100 (special cases).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

ZERO_DECIMAL = {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga",
                "pyg", "rwf", "vnd", "vuv", "xaf", "xof", "xpf"}
THREE_DECIMAL = {"bhd", "jod", "kwd", "omr", "tnd"}


def minor_to_decimal(minor: int, currency: str) -> Decimal:
    cur = currency.lower()
    exp = 0 if cur in ZERO_DECIMAL else 3 if cur in THREE_DECIMAL else 2
    return Decimal(int(minor)).scaleb(-exp)


def d2(value: Decimal) -> str:
    return str(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
