#!/usr/bin/env python3
"""cli-anything-github-billing: GitHub billed usage per repo, read-only.

Usage:
    cli-anything-github-billing --json status --org my-org
    cli-anything-github-billing --json spend month --org my-org [--month 2026-11]
    cli-anything-github-billing            # REPL
"""

from __future__ import annotations

import functools
import json
import shlex
import sys
from datetime import datetime, timezone

import click

from cli_anything.github_billing import __version__
from cli_anything.github_billing.core.client import GitHubClient, get_token, to_rows, usage_items, usage_path
from cli_anything.github_billing.core.spendmodel import bounds, build, month_or_now, settled

NAME = "github-billing"
_repl_mode = False
# Swapped in tests.
_client_factory = GitHubClient


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _client() -> GitHubClient:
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
    """GitHub billed usage (Actions, Packages, Copilot, ...) per repo. Read-only.

    Token from GITHUB_TOKEN. Never written to disk. Needs enhanced billing.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


account_opts = [click.option("--org", help="Organization login (token of an org admin)."),
                click.option("--user", help="User login (token of that user).")]


def _account(f):
    for opt in reversed(account_opts):
        f = opt(f)
    return f


@cli.command()
@_account
@click.pass_obj
@handle_error
def status(st, org, user):
    """Token works and can read billing usage (current month)."""
    path = usage_path(org, user)
    month = _now().strftime("%Y-%m")
    items = usage_items(_client(), path, month)
    _out(st, {"ok": True, "token_env": "GITHUB_TOKEN", "account": org or user,
              "kind": "org" if org else "user", "items_this_month": len(items)})


@cli.group()
def spend():
    """Billed spend."""


@spend.command("month")
@_account
@click.option("--month", help="YYYY-MM, UTC. Default: current month.")
@click.pass_obj
@handle_error
def spend_month(st, org, user, month):
    """Net billed usage for one month, one line per (product/sku, repo)."""
    now = _now()
    month = month_or_now(month, now)
    path = usage_path(org, user)
    start, end = bounds(month)
    if start > now:
        raise ValueError(f"{month} has not started yet.")
    rows = to_rows(usage_items(_client(), path, month), month)
    _out(st, build(month, "USD", rows, complete=settled(end, now), account=org or user))


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.github_billing.utils.repl_skin import ReplSkin

    skin = ReplSkin(NAME, version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {"status --org O | --user U": "Token works",
                "spend month --org O | --user U [--month YYYY-MM]": "Billed usage for a month",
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
