"""Which Medusa payment a refund goes to, and how much is left on it.

left = captured_amount - refunded_amount, per payment in the order's payment
collections, in the server's own units. One refund = one payment. An amount
no single payment covers is refused.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from cli_anything.medusa.core.client import MedusaError


def _dec(v, what: str) -> Decimal:
    if v is None or isinstance(v, bool):
        raise MedusaError(f"{what} is {v!r}, not a number")
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise MedusaError(f"{what} is {v!r}, not a number") from None
    if not d.is_finite():
        raise MedusaError(f"{what} is not finite")
    return d


def plan(order: dict, amount: Decimal) -> dict:
    if not isinstance(order, dict) or "id" not in order:
        raise MedusaError("Order not found.")
    cur = order.get("currency_code")
    if not isinstance(cur, str) or not cur:
        raise MedusaError("order has no currency_code")
    pcs = order.get("payment_collections")
    if not isinstance(pcs, list):
        raise MedusaError("order has no payment_collections (fields not expanded?)")
    left = {}
    for pc in pcs:
        for p in pc.get("payments") or []:
            if str(p.get("currency_code", cur)).lower() != cur.lower():
                raise MedusaError(f"payment {p.get('id')} in {p.get('currency_code')}, order in {cur}.")
            left[p["id"]] = (_dec(p.get("captured_amount"), f"payment {p.get('id')} captured_amount")
                             - _dec(p.get("refunded_amount") or 0, f"payment {p.get('id')} refunded_amount"))
    pick = next((k for k, v in left.items() if v >= amount), None)
    if pick is None:
        best = max(left.values(), default=Decimal(0))
        raise MedusaError(f"Refund {amount} {cur.upper()} is more than any one captured payment has left "
                          f"(most: {best}, whole order: {sum(left.values(), Decimal(0))}).")
    return {"order_id": order["id"], "display_id": order.get("display_id"), "amount": str(amount),
            "currency": cur.upper(), "payment_id": pick, "left_on_payment": str(left[pick]),
            "order_total": str(order.get("total"))}
