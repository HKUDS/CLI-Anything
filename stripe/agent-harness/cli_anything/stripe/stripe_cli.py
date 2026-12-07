#!/usr/bin/env python3
"""cli-anything-stripe: sell, refund and read revenue on Stripe from the shell.

Usage:
    export STRIPE_API_KEY=sk_test_...
    cli-anything-stripe --json product create --name "Pro plan"
    cli-anything-stripe --json report mrr
    cli-anything-stripe            # REPL
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys
import time
from pathlib import Path

import click

from cli_anything.stripe import __version__
from cli_anything.stripe.core.client import StripeClient, get_api_key
from cli_anything.stripe.core.guard import (
    KEY_TTL_HOURS,
    AuditLog,
    GuardConfig,
    GuardError,
    check_mode,
    check_refund,
    is_stale,
    new_key,
    request_id,
    spend_lock,
)
from cli_anything.stripe.core.money import format_minor, to_minor
from cli_anything.stripe.core.reports import PAYING, churn, mrr, skipped_items

_repl_mode = False
_client_factory = StripeClient  # tests swap this for a fake


# ── state + output ───────────────────────────────────────────────────


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_STRIPE_HOME") or Path.home() / ".cli-anything-stripe")


def _audit() -> AuditLog:
    return AuditLog(_home() / "audit.jsonl")


def _connect(st: dict):
    """Return (client, mode). Raises on missing key or live key without --live."""
    key = get_api_key()
    mode = check_mode(key, st["live"])
    return _client_factory(key), mode


def _mode_if_key(st: dict):
    key = os.environ.get("STRIPE_API_KEY", "").strip()
    return check_mode(key, st["live"]) if key else None


def _out(st: dict, data, message: str = "", columns: list[str] | None = None):
    if st["json"]:
        click.echo(json.dumps(data, indent=2, default=str))
        return
    if message:
        click.echo(message)
    if columns and isinstance(data, dict) and "data" in data:
        for row in data["data"]:
            click.echo("  ".join(str(row.get(c, "")) for c in columns))
        click.echo(f"({data['count']} rows)")
    elif isinstance(data, dict):
        for k, v in data.items():
            click.echo(f"{k}: {json.dumps(v, default=str) if isinstance(v, (dict, list)) else v}")
    else:
        click.echo(str(data))


def _rows(rows: list[dict]) -> dict:
    return {"data": rows, "count": len(rows)}


def handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError) as e:
            ctx = click.get_current_context()
            st = ctx.find_root().obj or {}
            if st.get("json"):
                click.echo(json.dumps({"error": str(e), "type": type(e).__name__}))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _write(st: dict, action: str, method: str, path: str, params: dict, *,
           dry_run: bool, yes: bool, needs_yes: bool = False,
           extra: dict | None = None, mode: str | None = None, client=None,
           idem_key: str | None = None):
    """Run one write with the money guard. Returns the Stripe object, or None on dry run."""
    extra = extra or {}
    if dry_run:
        if mode is None:
            mode = _mode_if_key(st)
        _out(st, {"dry_run": True, "action": action, "method": method, "path": path,
                  "params": params, "mode": mode, **extra},
             "Dry run. Nothing sent to Stripe.")
        return None
    if client is None:
        client, mode = _connect(st)
    if (needs_yes or mode == "live") and not yes:
        where = " in LIVE mode" if mode == "live" else ""
        raise GuardError(
            f"{action}{where} changes real data. Preview with --dry-run, "
            "then re-run with --yes."
        )
    rid = request_id(method, path, params)
    key = (idem_key or _pick_key(action, method, path, params, mode, money=False)
           if method == "POST" else None)  # refund passes the key it already picked
    # audit_key names every attempt, so `audit resolve --key` can settle a
    # DELETE too. Stripe takes no Idempotency-Key on DELETE, so it isn't sent.
    entry = {"action": action, "mode": mode, "method": method, "path": path,
             "idempotency_key": key, "audit_key": key or new_key(), "request_id": rid, **extra}
    # Log before sending. If the audit log can't be written, nothing goes to
    # Stripe: no unrecorded write, and money caps can't be bypassed.
    _audit().append({**entry, "ok": False, "outcome": "pending"})
    try:
        result = client.request(method, path, params, idempotency_key=key)
    except Exception as e:
        # Network error or 5xx: Stripe may have done it. Keep it as "unknown"
        # so money caps still count it. 4xx = Stripe refused = "failed".
        status = getattr(e, "status", 0)
        outcome = "failed" if 400 <= status < 500 else "unknown"
        _audit().append({**entry, "ok": False, "outcome": outcome, "error": str(e)})
        raise
    done = {**entry, "ok": True, "id": result.get("id")}
    if isinstance(result.get("amount"), int) and "amount" in extra:
        # A replayed POST returns the original object. Log what Stripe did.
        done["amount"] = result["amount"]
    _audit().append(done)
    return result


def _pick_key(action: str, method: str, path: str, params: dict, mode: str,
              money: bool, explicit: str | None = None) -> str:
    """Idempotency key for a POST.

    - Open attempt (timeout, 5xx, crash) of this same request -> reuse its key,
      so the retry replays it, even after UTC midnight.
    - Open attempt older than KEY_TTL_HOURS -> Stripe may have pruned the key.
      Money writes refuse until `audit resolve`; other writes get a new key.
    - Otherwise a new random key: a new command is a new write.
    - explicit (--idempotency-key) can't reuse a key logged for a different
      request. On a money write it is refused once its first use is older
      than KEY_TTL_HOURS, whatever the outcome: Stripe may have pruned it,
      so the POST would be a new refund, not a replay.
    """
    rid = request_id(method, path, params)
    att = _audit().open_attempt(rid, mode)
    stale = bool(att) and is_stale(att["ts"])
    if explicit:
        if _audit().key_requests(explicit) - {rid}:
            raise GuardError(f"Idempotency key {explicit} was already used for a different "
                             "request. Pick a new key.")
        first = _audit().first_ts(explicit)
        if att and att["key"] != explicit:
            # Another key is still open for this same refund. A new key is a
            # new POST to Stripe, so both could go through.
            raise GuardError(
                f"An earlier {action} with the same params has no known outcome yet "
                f"(key {att['key']}, since {att['ts']}). Retry without --idempotency-key "
                f"to reuse that key, or check Stripe and run `audit resolve --key {att['key']} "
                "--outcome ok|failed` first.")
        if not (money and first and is_stale(first)):
            return explicit
        last = _audit().last_row(explicit) or {}
        if last.get("ok"):
            raise GuardError(
                f"Idempotency key {explicit} already succeeded at {last.get('ts')} "
                f"(id {last.get('id')}). It is over {KEY_TTL_HOURS}h old and Stripe may have "
                "dropped it, so sending it again could pay out twice. Check Stripe "
                "(e.g. `refund list`). For a new refund, run without --idempotency-key.")
        if att and att["key"] == explicit:
            raise GuardError(
                f"Idempotency key {explicit} has no known outcome since {first} and Stripe "
                "may have dropped it. Check Stripe (e.g. `refund list`), then run "
                f"`audit resolve --key {explicit} --outcome ok|failed`.")
        raise GuardError(
            f"Idempotency key {explicit} was first used at {first}, over {KEY_TTL_HOURS}h "
            "ago. Stripe may have dropped it. Run without --idempotency-key for a new write.")
    if att and not stale:
        return att["key"]
    if att and money:
        raise GuardError(
            f"An earlier {action} with the same params has no known outcome since "
            f"{att['ts']} (key {att['key']}). Stripe may have dropped that key, so a "
            "retry could pay out twice. Check Stripe (e.g. `refund list`), then run "
            f"`audit resolve --key {att['key']} --outcome ok|failed`.")
    return new_key()


def _list(st: dict, path: str, params: dict, limit: int | None):
    client, _ = _connect(st)
    clean = {k: v for k, v in params.items() if v is not None}
    return client.list_all(path, clean, limit=limit)


dry_run_opt = click.option("--dry-run", is_flag=True, help="Show the request, send nothing.")
yes_opt = click.option("--yes", is_flag=True, help="Confirm a guarded write.")
limit_opt = click.option("--limit", type=int, default=20, show_default=True, help="Max rows.")


# ── root ─────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.option("--live", is_flag=True, help="Allow a live (sk_live_/rk_live_) key.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json, live):
    """Stripe for agents: products, prices, payment links, refunds, MRR.

    Reads the key from STRIPE_API_KEY. Test keys work by default.
    Live keys need --live. Never accepts card numbers.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json, "live": live})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Show mode (test/live) and balance."""
    client, mode = _connect(st)
    bal = client.request("GET", "/v1/balance")

    def fmt(entries):
        return {e["currency"]: format_minor(e["amount"], e["currency"]) for e in entries or []}

    _out(st, {"mode": mode, "available": fmt(bal.get("available")),
              "pending": fmt(bal.get("pending"))})


# ── products ─────────────────────────────────────────────────────────


@cli.group()
def product():
    """Products you sell."""


@product.command("create")
@click.option("--name", required=True)
@click.option("--description")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def product_create(st, name, description, dry_run, yes):
    params = {"name": name}
    if description:
        params["description"] = description
    res = _write(st, "product.create", "POST", "/v1/products", params, dry_run=dry_run, yes=yes)
    if res is not None:
        _out(st, res, f"Created {res['id']}")


@product.command("list")
@click.option("--active/--all", default=True, help="Only active products (default).")
@limit_opt
@click.pass_obj
@handle_error
def product_list(st, active, limit):
    rows = _list(st, "/v1/products", {"active": True if active else None}, limit)
    _out(st, _rows(rows), columns=["id", "name", "active"])


@product.command("get")
@click.argument("product_id")
@click.pass_obj
@handle_error
def product_get(st, product_id):
    client, _ = _connect(st)
    _out(st, client.request("GET", f"/v1/products/{product_id}"))


@product.command("archive")
@click.argument("product_id")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def product_archive(st, product_id, dry_run, yes):
    """Set active=false. Stripe keeps the record."""
    res = _write(st, "product.archive", "POST", f"/v1/products/{product_id}",
                 {"active": False}, dry_run=dry_run, yes=yes)
    if res is not None:
        _out(st, res, f"Archived {product_id}")


# ── prices ───────────────────────────────────────────────────────────


@cli.group()
def price():
    """Prices (one-time or recurring) attached to a product."""


@price.command("create")
@click.option("--product", "product_id", required=True)
@click.option("--amount", required=True, help="Human amount, e.g. 9.99 (not cents).")
@click.option("--currency", required=True, help="ISO code, e.g. usd, eur, vnd.")
@click.option("--interval", type=click.Choice(["day", "week", "month", "year"]),
              help="Omit for a one-time price.")
@click.option("--interval-count", type=int, default=1, show_default=True)
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def price_create(st, product_id, amount, currency, interval, interval_count, dry_run, yes):
    currency = currency.lower()
    minor = to_minor(amount, currency)
    params = {"product": product_id, "unit_amount": minor, "currency": currency}
    if interval:
        params["recurring"] = {"interval": interval, "interval_count": interval_count}
    res = _write(st, "price.create", "POST", "/v1/prices", params, dry_run=dry_run, yes=yes,
                 extra={"amount_display": format_minor(minor, currency)})
    if res is not None:
        _out(st, res, f"Created {res['id']} ({format_minor(minor, currency)})")


@price.command("list")
@click.option("--product", "product_id")
@limit_opt
@click.pass_obj
@handle_error
def price_list(st, product_id, limit):
    rows = _list(st, "/v1/prices", {"product": product_id}, limit)
    _out(st, _rows(rows), columns=["id", "product", "unit_amount", "currency", "type"])


# ── payment links ────────────────────────────────────────────────────


@cli.group("payment-link")
def payment_link():
    """Hosted checkout URLs. The buyer pays on Stripe's page."""


@payment_link.command("create")
@click.option("--price", "price_id", required=True)
@click.option("--quantity", type=int, default=1, show_default=True)
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def payment_link_create(st, price_id, quantity, dry_run, yes):
    params = {"line_items": [{"price": price_id, "quantity": quantity}]}
    res = _write(st, "payment_link.create", "POST", "/v1/payment_links", params,
                 dry_run=dry_run, yes=yes)
    if res is not None:
        _out(st, res, f"Payment link: {res.get('url')}")


@payment_link.command("list")
@limit_opt
@click.pass_obj
@handle_error
def payment_link_list(st, limit):
    rows = _list(st, "/v1/payment_links", {}, limit)
    _out(st, _rows(rows), columns=["id", "url", "active"])


@payment_link.command("deactivate")
@click.argument("link_id")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def payment_link_deactivate(st, link_id, dry_run, yes):
    res = _write(st, "payment_link.deactivate", "POST", f"/v1/payment_links/{link_id}",
                 {"active": False}, dry_run=dry_run, yes=yes)
    if res is not None:
        _out(st, res, f"Deactivated {link_id}")


# ── customers / subscriptions / invoices ─────────────────────────────


@cli.group()
def customer():
    """Read customers."""


@customer.command("list")
@click.option("--email")
@limit_opt
@click.pass_obj
@handle_error
def customer_list(st, email, limit):
    rows = _list(st, "/v1/customers", {"email": email}, limit)
    _out(st, _rows(rows), columns=["id", "email", "name"])


@customer.command("get")
@click.argument("customer_id")
@click.pass_obj
@handle_error
def customer_get(st, customer_id):
    client, _ = _connect(st)
    _out(st, client.request("GET", f"/v1/customers/{customer_id}"))


@cli.group()
def subscription():
    """Read and cancel subscriptions."""


@subscription.command("list")
@click.option("--status", type=click.Choice(
    ["active", "past_due", "trialing", "canceled", "unpaid", "incomplete", "all"]))
@click.option("--customer", "customer_id")
@limit_opt
@click.pass_obj
@handle_error
def subscription_list(st, status, customer_id, limit):
    rows = _list(st, "/v1/subscriptions", {"status": status, "customer": customer_id}, limit)
    _out(st, _rows(rows), columns=["id", "customer", "status"])


@subscription.command("cancel")
@click.argument("subscription_id")
@click.option("--at-period-end", is_flag=True, help="Stop renewal, keep access until period end.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def subscription_cancel(st, subscription_id, at_period_end, dry_run, yes):
    """Cancel now (default) or at period end. Needs --yes."""
    path = f"/v1/subscriptions/{subscription_id}"
    if at_period_end:
        method, params = "POST", {"cancel_at_period_end": True}
    else:
        method, params = "DELETE", {}
    res = _write(st, "subscription.cancel", method, path, params,
                 dry_run=dry_run, yes=yes, needs_yes=True)
    if res is not None:
        _out(st, res, f"Canceled {subscription_id}")


@cli.group()
def invoice():
    """Read invoices."""


@invoice.command("list")
@click.option("--customer", "customer_id")
@click.option("--status", type=click.Choice(["draft", "open", "paid", "uncollectible", "void"]))
@limit_opt
@click.pass_obj
@handle_error
def invoice_list(st, customer_id, status, limit):
    rows = _list(st, "/v1/invoices", {"customer": customer_id, "status": status}, limit)
    _out(st, _rows(rows), columns=["id", "customer", "status", "amount_due", "currency"])


# ── refunds ──────────────────────────────────────────────────────────


@cli.group()
def refund():
    """Refund a payment. Guarded: caps + --yes."""


@refund.command("create")
@click.option("--payment-intent", "payment_intent")
@click.option("--charge")
@click.option("--amount", help="Partial refund, human amount. Omit for full refund.")
@click.option("--reason", type=click.Choice(["duplicate", "fraudulent", "requested_by_customer"]))
@click.option("--idempotency-key", "idem_key",
              help="Set the Idempotency-Key yourself. Normally not needed: a retry after an error reuses the open attempt's key.")
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def refund_create(st, payment_intent, charge, amount, reason, idem_key, dry_run, yes):
    """Refund money to a customer. Needs --yes. Checks caps in config.json."""
    if bool(payment_intent) == bool(charge):
        raise ValueError("Pass exactly one of --payment-intent or --charge.")
    client, mode = _connect(st)
    if payment_intent:
        src = client.request("GET", f"/v1/payment_intents/{payment_intent}",
                             {"expand": ["latest_charge"]})
        charge_obj = src.get("latest_charge")
        if isinstance(charge_obj, dict):
            # amount_received is the original capture. Refunds live on the charge.
            refundable = (charge_obj.get("amount") or 0) - (charge_obj.get("amount_refunded") or 0)
        else:
            refundable = src.get("amount_received") or src.get("amount") or 0
        params = {"payment_intent": payment_intent}
    else:
        src = client.request("GET", f"/v1/charges/{charge}")
        refundable = (src.get("amount") or 0) - (src.get("amount_refunded") or 0)
        params = {"charge": charge}
    currency = src["currency"].lower()
    minor = to_minor(amount, currency) if amount else refundable
    if amount:
        params["amount"] = minor
    if reason:
        params["reason"] = reason

    cfg = GuardConfig.load(_home() / "config.json")
    # Lock so a parallel refund can't read the same daily total before ours is logged.
    with spend_lock(_home() / "spend.lock"):
        key = _pick_key("refund.create", "POST", "/v1/refunds", params, mode, money=True,
                        explicit=idem_key)
        # A retry of an open attempt replays it: don't count its reservation twice.
        spent = _audit().refunded_today(currency, mode, exclude_key=key)
        check_refund(cfg, mode, minor, currency, spent)
        res = _write(st, "refund.create", "POST", "/v1/refunds", params,
                     dry_run=dry_run, yes=yes, needs_yes=True, mode=mode, client=client,
                     idem_key=key,
                     extra={"amount": minor, "currency": currency,
                            "amount_display": format_minor(minor, currency)})
    if res is not None:
        _out(st, res, f"Refunded {format_minor(res.get('amount', minor), currency)} ({res['id']})")


@refund.command("list")
@limit_opt
@click.pass_obj
@handle_error
def refund_list(st, limit):
    rows = _list(st, "/v1/refunds", {}, limit)
    _out(st, _rows(rows), columns=["id", "amount", "currency", "status"])


# ── reports ──────────────────────────────────────────────────────────


@cli.group()
def report():
    """Revenue numbers: MRR, churn."""


def _display(amounts: dict[str, int]) -> dict[str, str]:
    return {cur: format_minor(v, cur) for cur, v in amounts.items()}


@report.command("mrr")
@click.pass_obj
@handle_error
def report_mrr(st):
    """List-price MRR from active + past_due subscriptions, per currency."""
    subs = _list(st, "/v1/subscriptions", {}, None)
    totals = mrr(subs)
    counted = sum(1 for s in subs if s.get("status") in PAYING)
    _out(st, {"mrr": totals, "display": _display(totals), "subscriptions_counted": counted,
              "skipped_items": skipped_items(subs)})


@report.command("churn")
@click.option("--days", type=int, default=30, show_default=True)
@click.pass_obj
@handle_error
def report_churn(st, days):
    """Subscriptions canceled in the last N days vs current paying count."""
    since = int(time.time()) - days * 86400
    canceled = _list(st, "/v1/subscriptions", {"status": "canceled"}, None)
    current = _list(st, "/v1/subscriptions", {}, None)
    active = sum(1 for s in current if s.get("status") in PAYING)
    res = churn(canceled, active, since)
    res["days"] = days
    res["lost_mrr_display"] = _display(res["lost_mrr"])
    _out(st, res)


# ── audit ────────────────────────────────────────────────────────────


@cli.group()
def audit():
    """Local log of every write this CLI sent."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    _out(st, _rows(_audit().read(limit=limit)), columns=["ts", "action", "mode", "ok", "id"])


@audit.command("resolve")
@click.option("--key", required=True, help="idempotency_key or audit_key of the open attempt (see audit list).")
@click.option("--outcome", required=True, type=click.Choice(["ok", "failed"]),
              help="ok = Stripe did it (check the dashboard). failed = it did not.")
@click.option("--id", "object_id", help="Stripe object id when outcome is ok, e.g. re_123.")
@click.pass_obj
@handle_error
def audit_resolve(st, key, outcome, object_id):
    """Settle a write with no known outcome, after checking Stripe yourself."""
    last = _audit().last_row(key)
    if last is None:
        raise ValueError(f"No audit row with idempotency_key or audit_key {key}.")
    if last.get("ok") or last.get("outcome") == "failed":
        raise ValueError(f"{key} is already settled.")
    keep = {k: last[k] for k in ("action", "mode", "method", "path", "idempotency_key", "audit_key",
                                 "request_id", "amount", "currency", "amount_display")
            if k in last}
    row = {**keep, "ok": outcome == "ok", "resolved_by": "user"}
    if outcome == "ok":
        row["id"] = object_id or f"manual:{key}"
    else:
        row["outcome"] = "failed"
    _audit().append(row)
    _out(st, row, f"Settled {key} as {outcome}.")


# ── REPL ─────────────────────────────────────────────────────────────


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.stripe.utils.repl_skin import ReplSkin

    skin = ReplSkin("stripe", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {
        "status": "Mode and balance",
        "product create|list|get|archive": "Products",
        "price create|list": "Prices",
        "payment-link create|list|deactivate": "Hosted checkout links",
        "customer list|get": "Customers",
        "subscription list|cancel": "Subscriptions",
        "invoice list": "Invoices",
        "refund create|list": "Refunds (guarded)",
        "report mrr|churn": "Revenue numbers",
        "audit list|resolve": "Local write log",
        "help": "This list",
        "quit": "Exit",
    }
    prefix = (["--json"] if st.get("json") else []) + (["--live"] if st.get("live") else [])
    while True:
        try:
            line = skin.get_input(pt_session, project_name="stripe")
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
