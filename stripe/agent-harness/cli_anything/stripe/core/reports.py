"""Revenue numbers computed from Stripe subscription objects.

MRR = sum of each recurring item's price normalized to one month.
Counts subscriptions with status active or past_due. Skips trialing
(not paying yet) and ignores coupons/discounts and tax, so the number
is list-price MRR. Grouped by currency, never converted.

Price amount: unit_amount, else unit_amount_decimal (fractional minor units).
Skipped and counted in skipped_items(): metered prices (quantity is not a
committed amount, real usage varies) and prices with no per-unit amount
(tiered).
"""

from __future__ import annotations

from decimal import Decimal

PAYING = {"active", "past_due"}
MONTHS_PER = {"day": 12 / 365, "week": 12 / 52, "month": 1.0, "year": 12.0}


def monthly_amount(unit_amount: int, quantity: int, interval: str,
                   interval_count: int) -> float:
    months = MONTHS_PER[interval] * max(int(interval_count or 1), 1)
    return unit_amount * quantity / months


def _unit(price: dict) -> float | None:
    if price.get("unit_amount") is not None:
        return price["unit_amount"]
    if price.get("unit_amount_decimal") is not None:
        return float(Decimal(str(price["unit_amount_decimal"])))
    return None


def _skip_reason(item: dict) -> str | None:
    price = item.get("price") or {}
    rec = price.get("recurring")
    if not rec:
        return "not_recurring"
    if rec.get("usage_type") == "metered":
        return "metered"
    if _unit(price) is None:
        return "no_unit_amount"
    return None


def _sub_monthly(sub: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in (sub.get("items") or {}).get("data", []):
        if _skip_reason(item):
            continue
        price = item["price"]
        rec = price["recurring"]
        cur = price["currency"].lower()
        out[cur] = out.get(cur, 0.0) + monthly_amount(
            _unit(price), item.get("quantity") or 1,
            rec["interval"], rec.get("interval_count", 1),
        )
    return out


def skipped_items(subscriptions: list[dict]) -> dict[str, int]:
    """Recurring items left out of MRR on paying subs, by reason (metered, no_unit_amount)."""
    out: dict[str, int] = {}
    for sub in subscriptions:
        if sub.get("status") not in PAYING:
            continue
        for item in (sub.get("items") or {}).get("data", []):
            r = _skip_reason(item)
            if r and r != "not_recurring":
                out[r] = out.get(r, 0) + 1
    return out


def _total(subs: list[dict]) -> dict[str, int]:
    acc: dict[str, float] = {}
    for sub in subs:
        for cur, amt in _sub_monthly(sub).items():
            acc[cur] = acc.get(cur, 0.0) + amt
    return {cur: round(v) for cur, v in acc.items()}


def mrr(subscriptions: list[dict]) -> dict[str, int]:
    return _total([s for s in subscriptions if s.get("status") in PAYING])


def churn(canceled: list[dict], active_count: int, since_ts: int) -> dict:
    """Subscriptions canceled at or after since_ts, against current active count.

    rate = canceled / (active + canceled). Approximation: uses today's active
    count, not the count at the start of the window.
    """
    lost = [s for s in canceled if (s.get("canceled_at") or 0) >= since_ts]
    denom = active_count + len(lost)
    return {
        "canceled": len(lost),
        "active": active_count,
        "rate": (len(lost) / denom) if denom else 0,
        "lost_mrr": _total(lost),
    }
