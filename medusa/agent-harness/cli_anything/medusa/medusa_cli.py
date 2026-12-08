#!/usr/bin/env python3
"""cli-anything-medusa: Medusa v2 store for agents. Catalog, orders, fulfillment,
refunds. Money rules in core/storeguard.py.

Usage:
    cli-anything-medusa --json status
    cli-anything-medusa --json refund create ORDER --amount 10.00 --dry-run
    cli-anything-medusa            # REPL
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

from cli_anything.medusa import __version__
from cli_anything.medusa.core import refunds
from cli_anything.medusa.core import storeguard as sg
from cli_anything.medusa.core.client import MedusaClient, get_key, get_store, mid

NAME = "medusa"
_repl_mode = False
# Swapped in tests.
_client_factory = MedusaClient


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_MEDUSA_HOME") or Path.home() / ".cli-anything-medusa")


def _config() -> sg.Config:
    return sg.Config.load(_home() / "config.json")


def _audit() -> sg.Audit:
    return sg.Audit(_home() / "audit.jsonl")


def _ctx(st: dict):
    """(client, store, mode, cfg). Live store without --live → refused, reads included."""
    cfg = _config()
    base, store = get_store()
    mode = sg.check_mode(cfg, store, st.get("live", False))
    return _client_factory(base, get_key()), store, mode, cfg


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
@click.option("--live", is_flag=True, help="Allow a backend not listed in test_stores.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json, live):
    """Medusa v2 for agents: products, orders, fulfillment, refunds.

    MEDUSA_URL (https://..., http only for localhost) + MEDUSA_API_KEY from env, never on disk.
    A store not in test_stores (~/.cli-anything-medusa/config.json) is live: needs --live.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json, "live": live})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Store, currencies, mode, open attempts."""
    client, store, mode, _ = _ctx(st)
    stores = client.get("/stores").get("stores") or []
    open_ = [a.key for a in sg.attempts(_audit().rows()) if a.open]
    _out(st, {"store": store, "name": (stores[0] if stores else {}).get("name"),
              "currencies": [c.get("currency_code") for c in (stores[0] if stores else {}).get("supported_currencies") or []],
              "mode": mode, "open_attempts": open_})


# ── catalog ──────────────────────────────────────────────────────────


@cli.group()
def product():
    """Products and variants (read)."""


@product.command("list")
@limit_opt
@click.option("--q", "q", help="Search text.")
@click.pass_obj
@handle_error
def product_list(st, limit, q):
    client, *_ = _ctx(st)
    rows = client.list_all("/products", "products",
                           {"fields": "id,title,status,*variants", **({"q": q} if q else {})}, limit)
    data = [{"id": p.get("id"), "title": p.get("title"), "status": p.get("status"),
             "variants": [{"id": v.get("id"), "title": v.get("title"), "sku": v.get("sku")}
                          for v in p.get("variants") or []]} for p in rows]
    _out(st, {"data": data, "count": len(data)})


# ── orders ───────────────────────────────────────────────────────────

ORDER_LIST_FIELDS = "id,display_id,status,payment_status,fulfillment_status,currency_code,total,created_at"
ORDER_FIELDS = ORDER_LIST_FIELDS + (",*items,*payment_collections,*payment_collections.payments,"
                                    "*payment_collections.payments.captures,"
                                    "*payment_collections.payments.refunds,*fulfillments")


@cli.group()
def order():
    """Orders: list, get, fulfill."""


@order.command("list")
@limit_opt
@click.pass_obj
@handle_error
def order_list(st, limit):
    client, *_ = _ctx(st)
    rows = client.list_all("/orders", "orders", {"fields": ORDER_LIST_FIELDS, "order": "-created_at"}, limit)
    _out(st, {"data": rows, "count": len(rows)})


def _order(client, order_id) -> dict:
    o = client.get(f"/orders/{mid(order_id)}", {"fields": ORDER_FIELDS}).get("order")
    if not isinstance(o, dict):
        raise ValueError(f"No order {order_id}.")
    return o


@order.command("get")
@click.argument("order_id")
@click.pass_obj
@handle_error
def order_get(st, order_id):
    client, *_ = _ctx(st)
    _out(st, _order(client, order_id))


def _item(spec: str) -> dict:
    item, sep, qty = spec.partition(":")
    if not sep or not qty.isdigit() or int(qty) < 1:
        raise ValueError(f"--item must be ITEM_ID:QTY, got {spec!r}")
    return {"id": mid(item), "quantity": int(qty)}


@order.command("fulfill")
@click.argument("order_id")
@click.option("--item", "items", multiple=True, required=True, help="ITEM_ID:QTY from `order get`. Repeatable.")
@click.option("--location", help="Stock location id. Default: the shipping option's location.")
@click.option("--no-notification", is_flag=True)
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def order_fulfill(st, order_id, items, location, no_notification, dry_run, yes):
    """Fulfill ITEMs of ORDER_ID. Needs --yes."""
    client, store, mode, cfg = _ctx(st)
    oid = mid(order_id)
    body = {"items": [_item(i) for i in items], **({"location_id": mid(location)} if location else {}),
            **({"no_notification": True} if no_notification else {})}

    def thunk(key):
        r = client.write(f"/orders/{oid}/fulfillments", body)
        return {"id": oid, "fulfillment_status": (r.get("order") or {}).get("fulfillment_status")}

    _write(st, mode, cfg, "order.fulfill", {"store": store, "order": oid, "fulfillment": body},
           thunk, dry_run=dry_run, yes=yes, needs_yes=True)


# ── refunds ──────────────────────────────────────────────────────────


@cli.group()
def refund():
    """Refunds. Caps from config, --yes, audit."""


def _number(d):
    """Medusa wants a JSON number. At most 3 dp (storeguard.money), so float is exact enough to print back."""
    return int(d) if d == d.to_integral_value() else float(d)


@refund.command("create")
@click.argument("order_id")
@click.option("--amount", required=True, help="Major units, e.g. 10.00, in the order currency.")
@click.option("--note")
@click.option("--reason-id", help="Refund reason id.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def refund_create(st, order_id, amount, note, reason_id, dry_run, yes):
    """Refund AMOUNT back to one captured payment of ORDER_ID. Needs --yes."""
    amount = sg.money(amount, "--amount")
    client, store, mode, cfg = _ctx(st)
    p = refunds.plan(_order(client, order_id), amount)
    extra = {**({"note": note} if note else {}), **({"refund_reason_id": mid(reason_id)} if reason_id else {})}

    def thunk(key):
        r = client.write(f"/payments/{p['payment_id']}/refund",
                         {"amount": _number(amount), **extra, "idempotency_key": key})
        return {"id": (r.get("payment") or {}).get("id"), "amount": p["amount"], "currency": p["currency"]}

    _write(st, mode, cfg, "refund.create", {"store": store, **p}, thunk, dry_run=dry_run, yes=yes,
           needs_yes=True, refund=(amount, p["currency"]))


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
    from cli_anything.medusa.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status": "Store + mode", "product list": "Catalog", "order list|get|fulfill": "Orders",
                "refund create ORDER --amount X": "Refund (--dry-run, --yes)",
                "audit list|resolve": "Write log",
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
