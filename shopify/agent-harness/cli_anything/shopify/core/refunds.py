"""Which payment a refund goes back to, and how much is left.

Shopify refunds money against a parent transaction (a successful SALE or
CAPTURE). Left on a parent = its amount - successful REFUNDs pointing at it.
One refund = one parent. An amount no single parent covers is refused: split
it yourself, each part is its own guarded refund.

Shop currency only. When the buyer paid in another currency (presentment),
Shopify takes refund amounts in that currency, so shopMoney sums and caps
would be in the wrong one: refused, refund it in Shopify admin.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from cli_anything.shopify.core.client import ShopifyError

PAYMENT_KINDS = ("SALE", "CAPTURE")


def _money(bag, what: str) -> tuple[Decimal, str]:
    try:
        m = bag["shopMoney"]
        amt = Decimal(str(m["amount"]))
        cur = str(m["currencyCode"]).upper()
    except (KeyError, TypeError, InvalidOperation):
        raise ShopifyError(f"{what} has no shopMoney amount/currencyCode") from None
    if not amt.is_finite():
        raise ShopifyError(f"{what} amount is not finite")
    return amt, cur


def plan(order: dict, amount: Decimal) -> dict:
    if not isinstance(order, dict):
        raise ShopifyError("Order not found.")
    _, currency = _money(order.get("currentTotalPriceSet"), "order total")
    shown = order.get("presentmentCurrencyCode")
    if not isinstance(shown, str) or shown.upper() != currency:
        raise ShopifyError(f"Order {order.get('name')} was paid in {shown}, the shop runs in {currency}. "
                           "Multi-currency refunds are not handled here. Refund it in Shopify admin.")
    txs = order.get("transactions")
    if not isinstance(txs, list):
        raise ShopifyError("order has no transactions list")
    if "transactions" in (order.get("truncated") or []):
        raise ShopifyError("Order has more transactions than one read returns: can't tell what is left "
                           "to refund. Refund it in Shopify admin.")
    left: dict = {}
    info: dict = {}
    for t in txs:
        if t.get("status") != "SUCCESS":
            continue
        amt, cur = _money(t.get("amountSet"), f"transaction {t.get('id')}")
        if cur != currency:
            raise ShopifyError(f"transaction {t.get('id')} in {cur}, order in {currency}. Not handled.")
        if t.get("kind") in PAYMENT_KINDS:
            left[t["id"]] = left.get(t["id"], Decimal(0)) + amt
            info[t["id"]] = t
        elif t.get("kind") == "REFUND":
            parent = (t.get("parentTransaction") or {}).get("id")
            if parent is None:
                raise ShopifyError(f"refund {t.get('id')} has no parent transaction. Can't tell what is left.")
            left[parent] = left.get(parent, Decimal(0)) - amt
    total = sum((v for k, v in left.items() if k in info), Decimal(0))
    pick = next((k for k in info if left[k] >= amount), None)
    if pick is None:
        best = max((left[k] for k in info), default=Decimal(0))
        raise ShopifyError(f"Refund {amount} {currency} is more than any one payment has left "
                           f"(most on one payment: {best}, whole order: {total}).")
    return {"order_id": order["id"], "order_name": order.get("name"), "test_order": order.get("test"),
            "amount": str(amount), "currency": currency, "parent_id": pick,
            "gateway": info[pick].get("gateway"), "left_on_payment": str(left[pick]),
            "refundable_total": str(total)}
