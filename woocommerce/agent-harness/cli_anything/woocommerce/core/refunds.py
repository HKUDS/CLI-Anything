"""How much of a WooCommerce order is left to refund.

left = order total - every refund already on the order (refund totals come
negative). Only processing, completed and on-hold orders take refunds.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from cli_anything.woocommerce.core.client import WooError

REFUNDABLE = ("processing", "completed", "on-hold")


def _dec(v, what: str) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise WooError(f"{what} is {v!r}, not a number") from None
    if not d.is_finite() or v is None:
        raise WooError(f"{what} is {v!r}, not a number")
    return d


def plan(order: dict, amount: Decimal) -> dict:
    if not isinstance(order, dict) or "id" not in order:
        raise WooError("Order not found.")
    status = order.get("status")
    if status not in REFUNDABLE:
        raise WooError(f"Order {order['id']} is {status!r}. Refunds only on {', '.join(REFUNDABLE)}.")
    total = _dec(order.get("total"), "order total")
    cur = order.get("currency")
    if not isinstance(cur, str) or not cur:
        raise WooError("order has no currency")
    refunds = order.get("refunds")
    if not isinstance(refunds, list):
        raise WooError("order has no refunds list")
    done = sum((abs(_dec(r.get("total"), f"refund {r.get('id')} total")) for r in refunds), Decimal(0))
    left = total - done
    if amount > left:
        raise WooError(f"Refund {amount} {cur.upper()} is more than is left on order {order['id']} "
                       f"({left} of {total}).")
    return {"order_id": order["id"], "amount": str(amount), "currency": cur.upper(),
            "order_total": str(total), "already_refunded": str(done), "left_after": str(left - amount),
            "payment_method": order.get("payment_method")}
