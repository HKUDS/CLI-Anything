#!/usr/bin/env python3
"""cli-anything-porkbun: check, register and renew domains on Porkbun from the shell.

Usage:
    export PORKBUN_API_KEY=pk1_sb_...   PORKBUN_SECRET_API_KEY=sk1_sb_...
    cli-anything-porkbun --json domain check myproject.dev
    cli-anything-porkbun --json domain register myproject.dev --dry-run
    cli-anything-porkbun            # REPL
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys
from datetime import date
from pathlib import Path

import click

from cli_anything.porkbun import __version__
from cli_anything.porkbun.core.client import PorkbunClient, PorkbunError, get_keys
from cli_anything.porkbun.core.guard import (
    AuditLog,
    GuardConfig,
    GuardError,
    check_mode,
    check_spend,
    spend_lock,
    idempotency_key,
    request_id,
)
from cli_anything.porkbun.core.money import fmt_cents, to_cents
from cli_anything.porkbun.core.reports import renewal_forecast

_repl_mode = False
_client_factory = PorkbunClient  # tests swap this for a fake
LIST_PAGE = 1000


# ── state + output ───────────────────────────────────────────────────


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_PORKBUN_HOME") or Path.home() / ".cli-anything-porkbun")


def _audit() -> AuditLog:
    return AuditLog(_home() / "audit.jsonl")


def _connect(st: dict):
    api, secret = get_keys()
    mode = check_mode(api, st["live"])
    return _client_factory(api, secret), mode


def _public_client():
    return _client_factory(os.environ.get("PORKBUN_API_KEY"), os.environ.get("PORKBUN_SECRET_API_KEY"))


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


def handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError) as e:
            st = click.get_current_context().find_root().obj or {}
            if st.get("json"):
                err = {"error": str(e), "type": type(e).__name__}
                if isinstance(e, PorkbunError):
                    err.update({"code": e.code, "retryable": e.retryable})
                click.echo(json.dumps(err))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _check(client, domain: str) -> dict:
    return client.call(f"/domain/checkDomain/{domain}")["response"]


def _yesno(v) -> bool:
    return str(v).lower() in ("yes", "1", "true")


def _purchase(st, client, mode, action: str, path: str, domain: str, body: dict,
              guess: int, max_price: str | None, dry_run: bool, yes: bool):
    """Quote with server dryRun, check guards, then buy. Returns order or None."""
    quote = client.call(path, {**body, "cost": guess, "dryRun": True})
    if not quote.get("wouldSucceed") and quote.get("cost") and quote["cost"] != guess:
        quote = client.call(path, {**body, "cost": quote["cost"], "dryRun": True})
    cost = int(quote.get("cost") or guess)
    summary = {
        "dry_run": True, "mode": mode, "action": action, "domain": domain,
        "cost": cost, "cost_display": fmt_cents(cost),
        "would_succeed": bool(quote.get("wouldSucceed")),
        "balance": quote.get("balance"),
        "sufficient_funds": quote.get("sufficientFunds"),
        "within_monthly_spend_limit": quote.get("withinMonthlySpendLimit"),
        "message": quote.get("message"),
    }
    if not quote.get("wouldSucceed"):
        raise PorkbunError(f"Porkbun says {action} would fail: {quote.get('message') or 'no reason given'}")
    if max_price is not None and cost > to_cents(max_price):
        raise GuardError(f"Quote {fmt_cents(cost)} is over --max-price {fmt_cents(to_cents(max_price))}.")
    cfg = GuardConfig.load(_home() / "config.json")
    # Lock so a parallel purchase can't read the same daily total before ours is logged.
    with spend_lock(_home() / "spend.lock"):
        try:
            check_spend(cfg, mode, cost, _audit().spent_today(mode))
            blocked = None
        except GuardError as e:
            if not dry_run:
                raise
            blocked = str(e)  # dry run still shows the quote, so the user can set caps
        if dry_run:
            _out(st, {**summary, "allowed": blocked is None, "blocked_by": blocked},
                 "Dry run. Porkbun quoted, nothing bought.")
            return None
        if not yes:
            raise GuardError(f"{action} {domain} costs {fmt_cents(cost)}. "
                             "Re-run with --yes to buy, or --dry-run to see the quote.")
        real = {**body, "cost": cost}
        rid = request_id(path, real)
        # Reuse the key of an unsettled attempt (e.g. a timeout before UTC
        # midnight), so the retry can't become a second order.
        key = _audit().open_key(rid, mode) or idempotency_key(path, real)
        entry = {"action": action, "mode": mode, "domain": domain, "cost": cost,
                 "idempotency_key": key, "request_id": rid}
        # Reserve before buying. If the audit log can't be written, nothing
        # goes to Porkbun, so the daily cap can't be bypassed.
        _audit().append({**entry, "ok": False, "outcome": "pending"})
        try:
            order = client.call(path, real, idempotency_key=key)
        except Exception as e:
            # Network error or 5xx: Porkbun may have charged. "unknown" keeps it
            # in the daily cap until a retry with the same key settles it.
            definite = (isinstance(e, PorkbunError) and e.code != "NETWORK"
                        and e.http_status is not None and e.http_status < 500)
            _audit().append({**entry, "ok": False, "outcome": "failed" if definite else "unknown",
                             "error": str(e)})
            raise
        _audit().append({**entry, "ok": True, "order_id": order.get("orderId")})
        return order


dry_run_opt = click.option("--dry-run", is_flag=True, help="Get Porkbun's quote, buy nothing.")
yes_opt = click.option("--yes", is_flag=True, help="Confirm the purchase.")
max_price_opt = click.option("--max-price", help="Refuse if quote is above this, in USD (e.g. 15.00).")


# ── root ─────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.option("--live", is_flag=True, help="Allow a live (non pk1_sb_) key.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json, live):
    """Porkbun domains for agents: price, check, register, renew, forecast.

    Keys from PORKBUN_API_KEY and PORKBUN_SECRET_API_KEY. Sandbox keys
    (pk1_sb_) work by default. Live keys need --live.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json, "live": live})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Check keys, mode (sandbox/live), scopes."""
    client, mode = _connect(st)
    r = client.call("/ping")
    _out(st, {"mode": mode, "credentials_valid": r.get("credentialsValid"),
              "account": r.get("account"), "scopes": r.get("scopes"), "your_ip": r.get("yourIp")})


@cli.group()
def price():
    """Public TLD prices (USD). No keys needed."""


@price.command("list")
@click.option("--tld", help="Comma list, e.g. com,dev,io. Omit for all.")
@click.pass_obj
@handle_error
def price_list(st, tld):
    body = {"tlds": [t.strip().lstrip(".").lower() for t in tld.split(",") if t.strip()]} if tld else {}
    r = _public_client().call("/pricing/get", body, auth=False)
    _out(st, {"pricing": r.get("pricing", {}), "unsupported": r.get("unsupported", [])})


# ── domains ──────────────────────────────────────────────────────────


@cli.group()
def domain():
    """Check, list, register, renew domains."""


@domain.command("check")
@click.argument("name")
@click.pass_obj
@handle_error
def domain_check(st, name):
    """Availability and price. Limit: 10 checks per 10 s."""
    client, _ = _connect(st)
    name = name.lower()
    r = _check(client, name)
    renewal = ((r.get("additional") or {}).get("renewal") or {}).get("price")
    _out(st, {
        "domain": name,
        "available": _yesno(r.get("avail")),
        "premium": _yesno(r.get("premium")),
        "price": r.get("price"),
        "price_cents": to_cents(r["price"]) if r.get("price") else None,
        "first_year_promo": _yesno(r.get("firstYearPromo")),
        "regular_price": r.get("regularPrice"),
        "renewal_cents": to_cents(renewal) if renewal else None,
        "min_years": r.get("minDuration") or 1,
        "in_your_account": r.get("inYourAccount"),
    })


@domain.command("list")
@click.option("--expiring-within-days", type=int)
@click.pass_obj
@handle_error
def domain_list(st, expiring_within_days):
    client, _ = _connect(st)
    rows = _list_domains(client, expiring_within_days)
    _out(st, {"data": rows, "count": len(rows)}, columns=["domain", "expireDate", "autoRenew"])


def _list_domains(client, expiring_within_days=None) -> list[dict]:
    rows, start = [], 0
    while True:
        body = {"start": start}
        if expiring_within_days is not None:
            body["expiringWithinDays"] = expiring_within_days
        page = client.call("/domain/listAll", body).get("domains") or []
        rows.extend(page)
        if len(page) < LIST_PAGE:
            return rows
        start += LIST_PAGE


@domain.command("register")
@click.argument("name")
@max_price_opt
@click.option("--whois-privacy/--no-whois-privacy", default=True, show_default=True)
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def domain_register(st, name, max_price, whois_privacy, dry_run, yes):
    """Buy a domain. Needs --yes. Uses account credit. Premium names refused."""
    client, mode = _connect(st)
    name = name.lower()
    chk = _check(client, name)
    if not _yesno(chk.get("avail")):
        raise PorkbunError(f"{name} is not available.")
    if _yesno(chk.get("premium")):
        raise PorkbunError(f"{name} is a premium name. Porkbun's API can't register premium names.")
    guess = to_cents(chk["price"]) * int(chk.get("minDuration") or 1)
    body = {"agreeToTerms": "yes", "whoisPrivacy": whois_privacy}
    order = _purchase(st, client, mode, "domain.register", f"/domain/create/{name}", name,
                      body, guess, max_price, dry_run, yes)
    if order is not None:
        _out(st, order, f"Registered {name} for {fmt_cents(order.get('cost', guess))}")


@domain.command("renew")
@click.argument("name")
@max_price_opt
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def domain_renew(st, name, max_price, dry_run, yes):
    """Renew a domain in your account. Needs --yes."""
    client, mode = _connect(st)
    name = name.lower()
    chk = _check(client, name)
    renewal = ((chk.get("additional") or {}).get("renewal") or {}).get("price") or chk.get("price")
    order = _purchase(st, client, mode, "domain.renew", f"/domain/renew/{name}", name,
                      {}, to_cents(renewal), max_price, dry_run, yes)
    if order is not None:
        _out(st, order, f"Renewed {name} until {order.get('expirationDate')}")


@domain.command("auto-renew")
@click.argument("name")
@click.argument("state", type=click.Choice(["on", "off"]))
@dry_run_opt
@yes_opt
@click.pass_obj
@handle_error
def domain_auto_renew(st, name, state, dry_run, yes):
    """Turn auto-renew on or off."""
    name = name.lower()
    path, body = f"/domain/updateAutoRenew/{name}", {"status": state}
    if dry_run:
        _out(st, {"dry_run": True, "action": "domain.auto_renew", "path": path, "body": body},
             "Dry run. Nothing sent.")
        return
    client, mode = _connect(st)
    if mode == "live" and not yes:
        raise GuardError("Live mode: re-run with --yes to change auto-renew.")
    entry = {"action": "domain.auto_renew", "mode": mode, "domain": name, "state": state}
    try:
        r = client.call(path, body, idempotency_key=idempotency_key(path, body))
    except Exception as e:
        _audit().append({**entry, "ok": False, "error": str(e)})
        raise
    _audit().append({**entry, "ok": True})
    _out(st, r, f"Auto-renew {state} for {name}")


# ── reports + audit ──────────────────────────────────────────────────


@cli.group()
def report():
    """Spend forecasts."""


@report.command("renewals")
@click.option("--days", type=int, default=365, show_default=True)
@click.pass_obj
@handle_error
def report_renewals(st, days):
    """Domains expiring within N days and their renewal cost at list price."""
    client, _ = _connect(st)
    domains = _list_domains(client, days)
    pricing = client.call("/pricing/get", {}, auth=False).get("pricing", {})
    r = renewal_forecast(domains, pricing, days, date.today())
    r["total_display"] = fmt_cents(r["total_cents"])
    r["auto_renew_display"] = fmt_cents(r["auto_renew_cents"])
    _out(st, r)


@cli.group()
def audit():
    """Local log of every write this CLI sent."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    rows = _audit().read(limit=limit)
    _out(st, {"data": rows, "count": len(rows)}, columns=["ts", "action", "mode", "domain", "cost", "ok"])


# ── REPL ─────────────────────────────────────────────────────────────


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.porkbun.utils.repl_skin import ReplSkin

    skin = ReplSkin("porkbun", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {
        "status": "Keys, mode, scopes",
        "price list [--tld com,dev]": "Public TLD prices",
        "domain check NAME": "Availability + price",
        "domain list": "Your domains",
        "domain register NAME": "Buy (guarded, needs --yes)",
        "domain renew NAME": "Renew (guarded, needs --yes)",
        "domain auto-renew NAME on|off": "Toggle auto-renew",
        "report renewals [--days N]": "Upcoming renewal cost",
        "audit list": "Local write log",
        "help": "This list",
        "quit": "Exit",
    }
    prefix = (["--json"] if st.get("json") else []) + (["--live"] if st.get("live") else [])
    while True:
        try:
            line = skin.get_input(pt_session, project_name="porkbun")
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
