#!/usr/bin/env python3
"""cli-anything-vercel: Vercel billed charges per project, read-only.

Usage:
    cli-anything-vercel --json status
    cli-anything-vercel --json spend month [--month 2026-11] [--team team_x]
    cli-anything-vercel            # REPL
"""

from __future__ import annotations

import functools
import json
import shlex
import sys
from datetime import datetime, timedelta, timezone

import click

from cli_anything.vercel import __version__
from cli_anything.vercel.core.client import LA, VercelClient, get_token, la_bounds, team_id, to_rows
from cli_anything.vercel.core.spendmodel import MONTH, build, settled

NAME = "vercel"
_repl_mode = False
# Swapped in tests.
_client_factory = VercelClient


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _client() -> VercelClient:
    return _client_factory(get_token())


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
    """Vercel billed charges per SKU and project. Read-only.

    Token from VERCEL_TOKEN, team from VERCEL_TEAM_ID or --team. Never written
    to disk. Months are America/Los_Angeles months, like Vercel's charge days.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


team_opt = click.option("--team", help="Team id. Default: VERCEL_TEAM_ID, else the token's own account.")


@cli.command()
@team_opt
@click.pass_obj
@handle_error
def status(st, team):
    """Token works and can read charges (yesterday, LA time)."""
    team = team_id(team)
    today = _now().astimezone(LA).replace(hour=0, minute=0, second=0, microsecond=0)
    start = (today - timedelta(days=1)).replace(hour=0)
    rows = _client().charges(start, today, team)
    _out(st, {"ok": True, "token_env": "VERCEL_TOKEN", "team": team, "charges_yesterday": len(rows)})


@cli.group()
def spend():
    """Billed spend."""


@spend.command("month")
@click.option("--month", help="YYYY-MM, America/Los_Angeles. Default: current LA month.")
@team_opt
@click.pass_obj
@handle_error
def spend_month(st, month, team):
    """BilledCost for one LA month, one line per (SKU, project)."""
    now = _now()
    if month is None:
        month = now.astimezone(LA).strftime("%Y-%m")
    elif not MONTH.match(month):
        raise ValueError(f"--month must be YYYY-MM, got {month!r}")
    team = team_id(team)
    start, end = la_bounds(month)
    if start > now:
        if month != now.astimezone(timezone.utc).strftime("%Y-%m"):
            raise ValueError(f"{month} has not started yet.")
        # The UTC month starts 7-8 h before the LA one. Callers that go by UTC
        # (devfinance) ask for it then: nothing billed yet, not an error.
        _out(st, build(month, "USD", [], complete=False, period_tz="America/Los_Angeles", team=team))
        return
    rows = to_rows(_client().charges(start, end, team), start, end)
    _out(st, build(month, "USD", rows, complete=settled(end, now), period_tz="America/Los_Angeles",
                   team=team))


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.vercel.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status [--team T]": "Token works",
                "spend month [--month YYYY-MM] [--team T]": "Billed charges for a LA month",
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
