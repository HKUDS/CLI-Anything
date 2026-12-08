#!/usr/bin/env python3
"""cli-anything-aws-cost: AWS Cost Explorer spend per service and project tag. Cached, capped.

Usage:
    cli-anything-aws-cost --json status
    cli-anything-aws-cost --json spend month [--month 2026-11] [--dry-run] [--refresh]
    cli-anything-aws-cost            # REPL
"""

from __future__ import annotations

import functools
import json
import shlex
import sys
from datetime import datetime, timezone

import click

from cli_anything.aws_cost import __version__
from cli_anything.aws_cost.core import guard as g
from cli_anything.aws_cost.core.client import MAX_PAGES, call, make_ce, make_sts, request, to_rows
from cli_anything.aws_cost.core.spendmodel import SpendError, bounds, build, month_or_now, settled

NAME = "aws-cost"
_repl_mode = False
# Swapped in tests.
_ce_factory = make_ce
_sts_factory = make_sts


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _config() -> g.Config:
    return g.Config.load(g.home() / "config.json")


def _out(st: dict, data: dict, message: str = "") -> None:
    if st.get("json"):
        click.echo(json.dumps(data, indent=2))
        return
    if message:
        click.echo(message)
    for k, v in data.items():
        if k == "lines":
            for line in v:
                click.echo(f"  {line['amount']:>12}  {line['item']}  {line['project'] or '-'}")
        else:
            click.echo(f"{k}: {json.dumps(v) if isinstance(v, (dict, list)) else v}")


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


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json):
    """AWS spend per service and project tag, from Cost Explorer. Read-only.

    AWS charges $0.01 per Cost Explorer request. Results are cached and
    requests capped per day (config max_ce_requests_per_day, default 20).
    Credentials: standard AWS chain. Never read or written by this CLI.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Who the credentials are (STS, free), requests today vs cap. Sends no Cost Explorer request."""
    cfg = _config()
    ident = call(_sts_factory().get_caller_identity)
    now = _now()
    _out(st, {"ok": True, "account": ident.get("Account"), "arn": ident.get("Arn"),
              "tag_key": cfg.tag_key, "requests_today": g.RequestLog(g.home() / "requests.jsonl").today(now),
              "max_ce_requests_per_day": cfg.max_ce_requests_per_day,
              "usd_per_request": g.USD_PER_REQUEST})


@cli.group()
def spend():
    """Billed spend."""


def _account() -> str:
    """Caller account from STS (free). Keys the cache."""
    acct = call(_sts_factory().get_caller_identity).get("Account")
    if not isinstance(acct, str) or not acct.isdigit():
        raise SpendError(f"STS returned account {acct!r}, not an account id")
    return acct


@spend.command("month")
@click.option("--month", help="YYYY-MM, UTC. Default: current month.")
@click.option("--refresh", is_flag=True, help="Skip the cache. Costs $0.01 per page.")
@click.option("--dry-run", is_flag=True, help="Cache hit, or what a fetch would cost. No Cost Explorer request (STS only, free).")
@click.pass_obj
@handle_error
def spend_month(st, month, refresh, dry_run):
    """NetUnblendedCost for one UTC month, one line per (service, project tag)."""
    cfg = _config()
    now = _now()
    month = month_or_now(month, now)
    start, end = bounds(month)
    if start > now:
        raise ValueError(f"{month} has not started yet.")
    home = g.home()
    cache, log = g.Cache(home / "cache"), g.RequestLog(home / "requests.jsonl")
    account = _account()
    with g.lock(home / ".lock"):
        hit = None if refresh else cache.get(month, account, cfg.tag_key, now)
        if hit is not None:
            _out(st, {**hit, "requests_sent": 0})
            return
        today = log.today(now)
        if dry_run:
            _out(st, {"dry_run": True, "month": month, "cache": {"hit": False},
                      "would_send": "1 request per page, usually 1",
                      "usd_per_request": g.USD_PER_REQUEST, "requests_today": today,
                      "max_ce_requests_per_day": cfg.max_ce_requests_per_day,
                      "allowed": today < cfg.max_ce_requests_per_day},
                 "Dry run. No Cost Explorer request sent.")
            return
        ce = _ce_factory()
        pages, token = [], None
        for n in range(1, MAX_PAGES + 1):
            t = _now()  # a run can cross UTC midnight: count and stamp each page on its own day
            today = log.today(t)
            if today >= cfg.max_ce_requests_per_day:
                raise g.GuardError(
                    f"{today} Cost Explorer request(s) sent today, cap is {cfg.max_ce_requests_per_day} "
                    f"(${g.USD_PER_REQUEST} each). Nothing sent"
                    + (f" for page {n}; no partial total" if pages else "")
                    + ". Raise max_ce_requests_per_day in config.json or wait for tomorrow (UTC).")
            log.append({"ts": t.isoformat(timespec="seconds"), "month": month, "page": n,
                        "account": account, "tag_key": cfg.tag_key})
            page = call(ce.get_cost_and_usage, **request(start, end, cfg.tag_key, token))
            pages.append(page)
            token = page.get("NextPageToken")
            if not token:
                break
        else:
            raise SpendError(f"still more pages after {MAX_PAGES}. Refusing a partial total.")
        rows, estimated = to_rows(pages, cfg.tag_key)
        complete = settled(end, now) and not estimated
        result = build(month, rows[0][3] if rows else "USD", rows, complete=complete,
                       aws_estimated=estimated, tag_key=cfg.tag_key)
        cache.put(month, account, cfg.tag_key, result, final=complete, now=now)
    _out(st, {**result, "cache": {"hit": False, "fetched_at": now.isoformat(timespec="seconds"),
                                  "final": complete},
              "requests_sent": len(pages)})


@cli.group()
def audit():
    """Local log of Cost Explorer requests sent."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    rows = g.RequestLog(g.home() / "requests.jsonl").rows()[-limit:]
    _out(st, {"data": rows, "count": len(rows)})


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.aws_cost.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status": "Credentials + requests today (free)",
                "spend month [--month YYYY-MM] [--dry-run] [--refresh]": "Spend for a month ($0.01/page on miss)",
                "audit list": "Requests sent",
                "help": "This list", "quit": "Exit"}
    prefix = ["--json"] if st.get("json") else []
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
