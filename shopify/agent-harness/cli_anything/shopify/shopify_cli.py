#!/usr/bin/env python3
"""cli-anything-shopify: Shopify store for agents. Catalog, orders, fulfillment,
refunds, buyer checkout links. Money rules in core/storeguard.py.

Usage:
    cli-anything-shopify --json status
    cli-anything-shopify --json refund create ORDER --amount 10.00 --dry-run
    cli-anything-shopify            # REPL
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

import click

from cli_anything.shopify import __version__
from cli_anything.shopify.core import refunds
from cli_anything.shopify.core import storeguard as sg
from cli_anything.shopify.core.client import ShopifyClient, get_store, get_token, gid, pages

NAME = "shopify"
_repl_mode = False
# Swapped in tests.
_client_factory = ShopifyClient

MONEY = "shopMoney { amount currencyCode }"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_SHOPIFY_HOME") or Path.home() / ".cli-anything-shopify")


def _config() -> sg.Config:
    return sg.Config.load(_home() / "config.json")


def _audit() -> sg.Audit:
    return sg.Audit(_home() / "audit.jsonl")


def _ctx(st: dict):
    """(client, store, mode, cfg). Live store without --live → refused, reads included."""
    cfg = _config()
    store = get_store()
    mode = sg.check_mode(cfg, store, st.get("live", False))
    return _client_factory(store, get_token()), store, mode, cfg


def _out(st: dict, data, message: str = "") -> None:
    if st.get("json"):
        click.echo(json.dumps(data, indent=2, default=str))
        return
    if message:
        click.echo(message)
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        for row in data["data"]:
            click.echo("  ".join(str(v) for v in row.values() if not isinstance(v, (dict, list))))
        data = {k: v for k, v in data.items() if k != "data"}
    if isinstance(data, dict):
        for k, v in data.items():
            click.echo(f"{k}: {json.dumps(v, default=str) if isinstance(v, (dict, list)) else v}")


def handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError, OSError) as e:
            st = click.get_current_context().find_root().obj or {}
            err = {"error": str(e), "type": type(e).__name__,
                   "code": getattr(e, "code", None), "retryable": bool(getattr(e, "retryable", False))}
            if st.get("json"):
                click.echo(json.dumps(err))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _write(st, mode, cfg, action, details, thunk, *, dry_run, yes, needs_yes, refund=None):
    """Every write: dry run, --yes, then storeguard.send (open-attempt rule, caps, audit)."""
    if dry_run:
        out = {"dry_run": True, "action": action, "mode": mode, **details, "allowed": True, "blocked_by": None}
        try:
            all_ = sg.attempts(_audit().rows())
            b = sg.blocker(all_, mode)
            if b is not None:
                raise sg.GuardError(f"open attempt {b.key} ({b.action}): run audit resolve first")
            if refund is not None:
                sg.check_refund(cfg, mode, refund[0], refund[1],
                                sg.refunded_today(all_, mode, refund[1], _now().strftime("%Y-%m-%d")))
        except sg.GuardError as e:
            out.update(allowed=False, blocked_by=str(e))
        _out(st, out, "Dry run. Nothing sent.")
        return
    if (needs_yes or mode == "live") and not yes:
        raise sg.GuardError(f"{action} needs --yes. Preview with --dry-run first.")
    result, key = sg.send(_audit(), mode, action, details, thunk, _now(), cfg, refund)
    _out(st, {"ok": True, "action": action, "mode": mode, "key": key, **details, "result": result})


dry_run_opt = click.option("--dry-run", is_flag=True, help="Show what would be sent. Sends nothing.")
yes_opt = click.option("--yes", is_flag=True, help="Confirm a guarded write.")
limit_opt = click.option("--limit", type=click.IntRange(1, 2500), default=50, show_default=True)


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.option("--live", is_flag=True, help="Allow a store not listed in test_stores.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json, live):
    """Shopify for agents: products, orders, fulfillment, refunds, checkout links.

    SHOPIFY_STORE (x.myshopify.com) + SHOPIFY_ACCESS_TOKEN from env, never on disk.
    A store not in test_stores (~/.cli-anything-shopify/config.json) is live: needs --live.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json, "live": live})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Store, currency, mode, open attempts."""
    client, store, mode, _ = _ctx(st)
    shop = client.query("{ shop { name myshopifyDomain currencyCode } }")["shop"]
    open_ = [a.key for a in sg.attempts(_audit().rows()) if a.open]
    _out(st, {"store": store, "name": shop.get("name"), "currency": shop.get("currencyCode"),
              "mode": mode, "api_version": client.url.split("/")[-2], "open_attempts": open_})


# ── catalog ──────────────────────────────────────────────────────────


@cli.group()
def product():
    """Products and variants (read)."""


@product.command("list")
@limit_opt
@click.option("--query", "q", help="Shopify search syntax, e.g. 'status:active'.")
@click.pass_obj
@handle_error
def product_list(st, limit, q):
    client, *_ = _ctx(st)
    rows = pages(client, """query($first: Int!, $after: String, $q: String) {
      products(first: $first, after: $after, query: $q, sortKey: ID) {
        nodes { id title status variantsCount { count }
                variants(first: 100) { nodes { id title sku price } pageInfo { hasNextPage } } }
        pageInfo { hasNextPage endCursor } } }""", "products", limit, {"q": q})
    data = [{"id": p["id"], "title": p["title"], "status": p["status"],
             "variants": (p.get("variants") or {}).get("nodes", []),
             "variants_count": (p.get("variantsCount") or {}).get("count"),
             "variants_truncated": bool(((p.get("variants") or {}).get("pageInfo") or {}).get("hasNextPage"))}
            for p in rows]
    _out(st, {"data": data, "count": len(data)})


# ── orders ───────────────────────────────────────────────────────────

ORDER_FIELDS = f"""id name createdAt test displayFinancialStatus displayFulfillmentStatus presentmentCurrencyCode
  currentTotalPriceSet {{ {MONEY} }} totalRefundedSet {{ {MONEY} }}"""


@cli.group()
def order():
    """Orders: list, get, fulfill."""


@order.command("list")
@limit_opt
@click.option("--query", "q", help="Shopify search syntax, e.g. 'financial_status:paid'.")
@click.pass_obj
@handle_error
def order_list(st, limit, q):
    client, *_ = _ctx(st)
    rows = pages(client, f"""query($first: Int!, $after: String, $q: String) {{
      orders(first: $first, after: $after, query: $q, sortKey: CREATED_AT, reverse: true) {{
        nodes {{ {ORDER_FIELDS} }} pageInfo {{ hasNextPage endCursor }} }} }}""", "orders", limit, {"q": q})
    _out(st, {"data": rows, "count": len(rows)})


# transactions is a plain list, not a connection: no pageInfo. A full page
# means there may be more, and the refund planner can't vouch for what is left.
TX_LIMIT = 250


def _order(client, order_id: str) -> dict:
    """The order, plus "truncated": nested lists Shopify cut short."""
    o = client.query(f"""query($id: ID!) {{ order(id: $id) {{ {ORDER_FIELDS}
      lineItems(first: 250) {{ nodes {{ id title quantity sku }} pageInfo {{ hasNextPage }} }}
      fulfillmentOrders(first: 100) {{ nodes {{ id status }} pageInfo {{ hasNextPage }} }}
      transactions(first: {TX_LIMIT}) {{ id kind status gateway parentTransaction {{ id }} amountSet {{ {MONEY} }} }}
    }} }}""", {"id": gid("Order", order_id)})["order"]
    if o is None:
        raise ValueError(f"No order {order_id}.")
    cut = [k for k in ("lineItems", "fulfillmentOrders")
           if ((o.get(k) or {}).get("pageInfo") or {}).get("hasNextPage")]
    if len(o.get("transactions") or []) >= TX_LIMIT:
        cut.append("transactions")
    return {**o, "truncated": cut}


@order.command("get")
@click.argument("order_id")
@click.pass_obj
@handle_error
def order_get(st, order_id):
    client, *_ = _ctx(st)
    _out(st, _order(client, order_id))


@order.command("fulfill")
@click.argument("order_id")
@click.option("--tracking-number")
@click.option("--tracking-company")
@click.option("--tracking-url")
@click.option("--notify", is_flag=True, help="Email the customer.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def order_fulfill(st, order_id, tracking_number, tracking_company, tracking_url, notify, dry_run, yes):
    """Fulfill every open fulfillment order of ORDER_ID. Needs --yes."""
    client, store, mode, cfg = _ctx(st)
    o = _order(client, order_id)
    if "fulfillmentOrders" in o["truncated"]:
        raise ValueError(f"Order {o.get('name')} has more fulfillment orders than one read returns. "
                         "Fulfill it in Shopify admin: a partial fulfill would report ok with some left open.")
    fos = [f["id"] for f in (o.get("fulfillmentOrders") or {}).get("nodes", [])
           if f.get("status") in ("OPEN", "IN_PROGRESS")]
    if not fos:
        raise ValueError(f"Order {o.get('name')} has no open fulfillment order.")
    tracking = {k: v for k, v in {"number": tracking_number, "company": tracking_company,
                                  "url": tracking_url}.items() if v}
    fulfillment = {"lineItemsByFulfillmentOrder": [{"fulfillmentOrderId": f} for f in fos],
                   "notifyCustomer": notify, **({"trackingInfo": tracking} if tracking else {})}

    def thunk(key):
        p = client.mutate("""mutation($f: FulfillmentInput!) { fulfillmentCreate(fulfillment: $f) {
            fulfillment { id status } userErrors { field message } } }""", {"f": fulfillment},
                          "fulfillmentCreate")
        return {"id": (p.get("fulfillment") or {}).get("id")}

    _write(st, mode, cfg, "order.fulfill", {"store": store, "order": o["id"], "order_name": o.get("name"),
                                            "fulfillment": fulfillment},
           thunk, dry_run=dry_run, yes=yes, needs_yes=True)


# ── refunds ──────────────────────────────────────────────────────────


@cli.group()
def refund():
    """Refunds. Caps from config, --yes, audit."""


@refund.command("create")
@click.argument("order_id")
@click.option("--amount", required=True, help="Major units, e.g. 10.00, in the shop currency.")
@click.option("--note", help="Refund note.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def refund_create(st, order_id, amount, note, dry_run, yes):
    """Refund AMOUNT back to one payment of ORDER_ID. No restock. Needs --yes."""
    amount = sg.money(amount, "--amount")
    client, store, mode, cfg = _ctx(st)
    p = refunds.plan(_order(client, order_id), amount)
    tx = {"orderId": p["order_id"], "parentId": p["parent_id"], "kind": "REFUND",
          "gateway": p["gateway"], "amount": p["amount"]}
    refund_input = {"orderId": p["order_id"], "transactions": [tx], **({"note": note} if note else {})}

    def thunk(key):
        r = client.mutate("""mutation($input: RefundInput!, $key: String!) {
            refundCreate(input: $input) @idempotent(key: $key) {
              refund { id totalRefundedSet { shopMoney { amount currencyCode } } }
              userErrors { field message } } }""", {"input": refund_input, "key": key}, "refundCreate")
        return {"id": (r.get("refund") or {}).get("id"), "amount": p["amount"], "currency": p["currency"]}

    _write(st, mode, cfg, "refund.create", {"store": store, **p}, thunk, dry_run=dry_run, yes=yes,
           needs_yes=True, refund=(amount, p["currency"]))


# ── checkout links ───────────────────────────────────────────────────


@cli.group("checkout-link")
def checkout_link():
    """Buyer checkout links (draft order invoice URL). Buyer pays on Shopify."""


@checkout_link.command("create")
@click.option("--variant", "variants", multiple=True, required=True, help="Variant id. Repeatable.")
@click.option("--quantity", type=click.IntRange(1, 1000), default=1, show_default=True)
@click.option("--email", help="Buyer email on the draft order. No email is sent.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def checkout_link_create(st, variants, quantity, email, dry_run, yes):
    """Draft order for VARIANTs; prints its invoiceUrl. Live needs --yes."""
    client, store, mode, cfg = _ctx(st)
    draft = {"lineItems": [{"variantId": gid("ProductVariant", v), "quantity": quantity} for v in variants],
             **({"email": email} if email else {})}

    def thunk(key):
        p = client.mutate(f"""mutation($input: DraftOrderInput!) {{ draftOrderCreate(input: $input) {{
            draftOrder {{ id invoiceUrl totalPriceSet {{ {MONEY} }} }} userErrors {{ field message }} }} }}""",
                          {"input": draft}, "draftOrderCreate")
        d = p.get("draftOrder") or {}
        return {"id": d.get("id"), "invoice_url": d.get("invoiceUrl"), "total": d.get("totalPriceSet")}

    _write(st, mode, cfg, "checkout_link.create", {"store": store, "draft_order": draft}, thunk,
           dry_run=dry_run, yes=yes, needs_yes=False)


# ── audit ────────────────────────────────────────────────────────────


@cli.group()
def audit():
    """Local log of every write."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    rows = _audit().rows()[-limit:]
    _out(st, {"data": rows, "count": len(rows)})


@audit.command("resolve")
@click.option("--key", required=True)
@click.option("--outcome", required=True, type=click.Choice(["ok", "failed"]))
@click.option("--id", "object_id", help="Id the store gave the object, if it exists.")
@click.pass_obj
@handle_error
def audit_resolve(st, key, outcome, object_id):
    """Settle an attempt with no known outcome, after checking the store admin."""
    _out(st, sg.resolve(_audit(), key, outcome, object_id))


# ── REPL ─────────────────────────────────────────────────────────────


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.shopify.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status": "Store + mode", "product list": "Catalog", "order list|get|fulfill": "Orders",
                "refund create ORDER --amount X": "Refund (--dry-run, --yes)",
                "checkout-link create --variant V": "Buyer checkout URL", "audit list|resolve": "Write log",
                "help": "This list", "quit": "Exit"}
    prefix = (["--json"] if st.get("json") else []) + (["--live"] if st.get("live") else [])
    while True:
        try:
            line = skin.get_input(pt_session, project_name=NAME)
        except (EOFError, KeyboardInterrupt):
            skin.print_goodbye()
            break
        if not line:
            continue
        if line in ("quit", "exit", "q"):
            skin.print_goodbye()
            break
        if line == "help":
            skin.help(commands)
            continue
        try:
            cli.main(prefix + shlex.split(line), standalone_mode=False)
        except SystemExit:
            pass
        except click.exceptions.ClickException as e:
            skin.error(e.format_message())
        except Exception as e:  # keep the REPL alive
            skin.error(str(e))


def main():
    cli()


if __name__ == "__main__":
    main()
