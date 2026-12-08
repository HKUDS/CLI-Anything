#!/usr/bin/env python3
"""cli-anything-woocommerce: WooCommerce store for agents. Catalog, orders, completion,
notes, refunds, buyer payment links. Money rules in core/storeguard.py.

Usage:
    cli-anything-woocommerce --json status
    cli-anything-woocommerce --json refund create ORDER --amount 10.00 --dry-run
    cli-anything-woocommerce            # REPL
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

from cli_anything.woocommerce import __version__
from cli_anything.woocommerce.core import refunds
from cli_anything.woocommerce.core import storeguard as sg
from cli_anything.woocommerce.core.client import WooClient, get_keys, get_store, num

NAME = "woocommerce"
_repl_mode = False
# Swapped in tests.
_client_factory = WooClient


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_WOOCOMMERCE_HOME") or Path.home() / ".cli-anything-woocommerce")


def _config() -> sg.Config:
    return sg.Config.load(_home() / "config.json")


def _audit() -> sg.Audit:
    return sg.Audit(_home() / "audit.jsonl")


def _ctx(st: dict):
    """(client, store, mode, cfg). Live store without --live → refused, reads included."""
    cfg = _config()
    base, store = get_store()
    mode = sg.check_mode(cfg, store, st.get("live", False))
    return _client_factory(base, *get_keys()), store, mode, cfg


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
limit_opt = click.option("--limit", type=click.IntRange(1, 5000), default=50, show_default=True)


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.option("--live", is_flag=True, help="Allow a store not listed in test_stores.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json, live):
    """WooCommerce for agents: products, orders, completion, notes, refunds, payment links.

    WOOCOMMERCE_URL (https://...) + WOOCOMMERCE_KEY + WOOCOMMERCE_SECRET from env, never on disk.
    A store not in test_stores (~/.cli-anything-woocommerce/config.json) is live: needs --live.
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
    _, cur = client.get("/settings/general/woocommerce_currency")
    open_ = [a.key for a in sg.attempts(_audit().rows()) if a.open]
    _out(st, {"store": store, "currency": cur.get("value") if isinstance(cur, dict) else None,
              "mode": mode, "open_attempts": open_})


# ── catalog ──────────────────────────────────────────────────────────


@cli.group()
def product():
    """Products (read)."""


@product.command("list")
@limit_opt
@click.option("--status", type=click.Choice(["any", "publish", "draft", "pending", "private"]), default="any")
@click.option("--search")
@click.pass_obj
@handle_error
def product_list(st, limit, status, search):
    client, *_ = _ctx(st)
    rows = client.list_all("/products", {"status": status, **({"search": search} if search else {})}, limit)
    data = [{"id": p.get("id"), "name": p.get("name"), "type": p.get("type"), "status": p.get("status"),
             "price": p.get("price"), "sku": p.get("sku")} for p in rows]
    _out(st, {"data": data, "count": len(data)})


# ── orders ───────────────────────────────────────────────────────────

STATUSES = ["any", "pending", "processing", "on-hold", "completed", "cancelled", "refunded", "failed"]


def _order_row(o: dict) -> dict:
    return {k: o.get(k) for k in ("id", "number", "status", "currency", "total", "date_created_gmt",
                                  "payment_method", "customer_id")}


@cli.group()
def order():
    """Orders: list, get, complete, note."""


@order.command("list")
@limit_opt
@click.option("--status", type=click.Choice(STATUSES), default="any")
@click.pass_obj
@handle_error
def order_list(st, limit, status):
    client, *_ = _ctx(st)
    rows = client.list_all("/orders", {"status": status, "orderby": "date", "order": "desc"}, limit)
    _out(st, {"data": [_order_row(o) for o in rows], "count": len(rows)})


def _order(client, order_id) -> dict:
    _, o = client.get(f"/orders/{num(order_id)}")
    if not isinstance(o, dict):
        raise ValueError(f"No order {order_id}.")
    return o


@order.command("get")
@click.argument("order_id")
@click.pass_obj
@handle_error
def order_get(st, order_id):
    client, *_ = _ctx(st)
    o = _order(client, order_id)
    _out(st, {**_order_row(o), "line_items": [{k: i.get(k) for k in ("id", "name", "quantity", "total")}
                                              for i in o.get("line_items") or []],
              "refunds": o.get("refunds"), "payment_url": o.get("payment_url")})


@order.command("complete")
@click.argument("order_id")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def order_complete(st, order_id, dry_run, yes):
    """Mark ORDER_ID completed (shipped). Woo emails the customer. Needs --yes."""
    client, store, mode, cfg = _ctx(st)
    o = _order(client, order_id)
    if o.get("status") not in ("processing", "on-hold"):
        raise ValueError(f"Order {o.get('id')} is {o.get('status')!r}, not processing or on-hold.")

    def thunk(key):
        r = client.write("PUT", f"/orders/{o['id']}", {"status": "completed"})
        return {"id": r.get("id"), "status": r.get("status")}

    _write(st, mode, cfg, "order.complete", {"store": store, "order": o["id"], "from": o.get("status")},
           thunk, dry_run=dry_run, yes=yes, needs_yes=True)


@order.command("note")
@click.argument("order_id")
@click.option("--text", required=True, help="e.g. 'Shipped with UPS 1Z...'.")
@click.option("--customer", is_flag=True, help="Show to the customer and email them.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def order_note(st, order_id, text, customer, dry_run, yes):
    """Add a note to ORDER_ID. --customer emails it: needs --yes."""
    client, store, mode, cfg = _ctx(st)
    oid = num(order_id)

    def thunk(key):
        r = client.write("POST", f"/orders/{oid}/notes", {"note": text, "customer_note": customer})
        return {"id": r.get("id")}

    _write(st, mode, cfg, "order.note", {"store": store, "order": oid, "note": text, "customer_note": customer},
           thunk, dry_run=dry_run, yes=yes, needs_yes=customer)


# ── refunds ──────────────────────────────────────────────────────────


@cli.group()
def refund():
    """Refunds. Caps from config, --yes, audit."""


@refund.command("create")
@click.argument("order_id")
@click.option("--amount", required=True, help="Major units, e.g. 10.00, in the order currency.")
@click.option("--reason")
@click.option("--manual", is_flag=True, help="Record only. Money is not sent back by the payment gateway.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def refund_create(st, order_id, amount, reason, manual, dry_run, yes):
    """Refund AMOUNT of ORDER_ID through its payment gateway (or --manual). No restock. Needs --yes."""
    amount = sg.money(amount, "--amount")
    client, store, mode, cfg = _ctx(st)
    p = refunds.plan(_order(client, order_id), amount)
    body = {"amount": p["amount"], "api_refund": not manual, "api_restock": False,
            **({"reason": reason} if reason else {})}

    def thunk(key):
        r = client.write("POST", f"/orders/{p['order_id']}/refunds", body)
        return {"id": r.get("id"), "amount": r.get("amount"), "currency": p["currency"],
                "refunded_payment": r.get("refunded_payment")}

    _write(st, mode, cfg, "refund.create", {"store": store, **p, "gateway_refund": not manual}, thunk,
           dry_run=dry_run, yes=yes, needs_yes=True, refund=(amount, p["currency"]))


# ── checkout links ───────────────────────────────────────────────────


@cli.group("checkout-link")
def checkout_link():
    """Buyer payment links: a pending order, paid on the store's own checkout page."""


@checkout_link.command("create")
@click.option("--product", "products", multiple=True, required=True, help="Product id. Repeatable.")
@click.option("--quantity", type=click.IntRange(1, 1000), default=1, show_default=True)
@click.option("--email", help="Billing email on the order.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def checkout_link_create(st, products, quantity, email, dry_run, yes):
    """Pending order for PRODUCTs; prints its payment_url. Live needs --yes."""
    client, store, mode, cfg = _ctx(st)
    body = {"status": "pending", "set_paid": False,
            "line_items": [{"product_id": num(p), "quantity": quantity} for p in products],
            **({"billing": {"email": email}} if email else {})}

    def thunk(key):
        r = client.write("POST", "/orders", body)
        return {"id": r.get("id"), "total": r.get("total"), "currency": r.get("currency"),
                "payment_url": r.get("payment_url"),
                **({} if r.get("payment_url") else
                   {"warning": "Store sent no payment_url. Order made; share the pay link from wp-admin."})}

    _write(st, mode, cfg, "checkout_link.create", {"store": store, "order": body}, thunk,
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
    from cli_anything.woocommerce.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status": "Store + mode", "product list": "Catalog", "order list|get|complete|note": "Orders",
                "refund create ORDER --amount X": "Refund (--dry-run, --yes)",
                "checkout-link create --product P": "Buyer payment URL", "audit list|resolve": "Write log",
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
