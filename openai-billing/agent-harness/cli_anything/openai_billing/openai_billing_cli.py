#!/usr/bin/env python3
"""cli-anything-openai-billing: OpenAI org costs per project, read-only.

Usage:
    cli-anything-openai-billing --json status
    cli-anything-openai-billing --json spend month [--month 2026-11]
    cli-anything-openai-billing            # REPL
"""

from __future__ import annotations

import functools
import json
import shlex
import sys
from datetime import datetime, timedelta, timezone

import click

from cli_anything.openai_billing import __version__
from cli_anything.openai_billing.core.client import OpenAIClient, cost_results, get_key, to_rows
from cli_anything.openai_billing.core.spendmodel import bounds, build, month_or_now, settled

NAME = "openai-billing"
_repl_mode = False
# Swapped in tests.
_client_factory = OpenAIClient


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _client() -> OpenAIClient:
    return _client_factory(get_key())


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
    """OpenAI billed spend per project and line item. Read-only.

    Key from OPENAI_ADMIN_KEY (Admin key). Never written to disk.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Key works and can read org costs (asks for the last day only)."""
    now = _now()
    rows = cost_results(_client(), now - timedelta(days=1), now)
    _out(st, {"ok": True, "key_env": "OPENAI_ADMIN_KEY", "results_last_day": len(rows)})


@cli.group()
def spend():
    """Billed spend."""


@spend.command("month")
@click.option("--month", help="YYYY-MM, UTC. Default: current month.")
@click.pass_obj
@handle_error
def spend_month(st, month):
    """Costs for one UTC month, one line per (line item, project)."""
    now = _now()
    month = month_or_now(month, now)
    start, end = bounds(month)
    if start > now:
        raise ValueError(f"{month} has not started yet.")
    rows = to_rows(cost_results(_client(), start, end))
    currency = rows[0][3] if rows else "USD"
    _out(st, build(month, currency, rows, complete=settled(end, now)))


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.openai_billing.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status": "Key works", "spend month [--month YYYY-MM]": "Costs for a month",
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
