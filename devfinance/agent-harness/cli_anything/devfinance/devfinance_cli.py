#!/usr/bin/env python3
"""cli-anything-devfinance: revenue, spend, burn and runway for a solo dev.

Reads the Stripe, Hetzner and Porkbun harnesses through their --json output,
saves dated snapshots, and reports. Optional push of spend into Firefly III.

Usage:
    cli-anything-devfinance --json pull
    cli-anything-devfinance --json report runway
    cli-anything-devfinance            # REPL
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import shutil
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import click

from cli_anything.devfinance import __version__
from cli_anything.devfinance.core.config import KNOWN_SOURCES, Config
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import fmt
from cli_anything.devfinance.core.reports import burn, month_report, runway, to_base
from cli_anything.devfinance.core.runner import PartialSource, SourceError, install_hint, run_cli
from cli_anything.devfinance.core.snapshots import latest_per_month, load_all, missing_sources, save
from cli_anything.devfinance.sources import SOURCES

FIREFLY = "cli-anything-firefly-iii"

_repl_mode = False
# Swapped in tests.
_run = run_cli
_which = shutil.which


def _now() -> datetime:
    return datetime.now(timezone.utc)


class GuardError(RuntimeError):
    pass


# ── state + output ───────────────────────────────────────────────────


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_DEVFINANCE_HOME") or Path.home() / ".cli-anything-devfinance")


def _config() -> Config:
    return Config.load(_home() / "config.json")


def _audit(entry: dict) -> None:
    path = _home() / "audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": _now().isoformat(timespec="seconds"), **entry}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def _booked(account_id: int) -> dict:
    """description -> amount last booked in Firefly by ledger sync (from audit.jsonl)."""
    path = _home() / "audit.jsonl"
    out: dict = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line) if line.strip() else {}
        if (r.get("action") == "ledger.create" and r.get("result") in ("created", "duplicate")
                and r.get("account", account_id) == account_id):
            out[r["description"]] = r["amount"]
    return out


def _gaps(snap: dict, cfg: Config) -> dict:
    """Snapshot errors plus enabled sources the snapshot never covered."""
    errors = dict(snap.get("errors") or {})
    for name in missing_sources(snap, cfg.sources):
        errors.setdefault(name, "not in this snapshot (enabled after it was taken)")
    return errors


def _out(st: dict, data, message: str = ""):
    if st["json"]:
        click.echo(json.dumps(data, indent=2, default=str))
        return
    if message:
        click.echo(message)
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        for row in data["data"]:
            click.echo("  ".join(str(v) for v in row.values()))
        rest = {k: v for k, v in data.items() if k != "data"}
        for k, v in rest.items():
            click.echo(f"{k}: {json.dumps(v, default=str) if isinstance(v, (dict, list)) else v}")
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
                click.echo(json.dumps({"error": str(e), "type": type(e).__name__}))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _latest_snapshot(month: str | None) -> dict:
    by_month = latest_per_month(load_all(_home()))
    if not by_month:
        raise RuntimeError("No snapshot yet. Run `cli-anything-devfinance pull` first.")
    key = month or list(by_month)[-1]
    if key not in by_month:
        raise RuntimeError(f"No snapshot for {key}. Have: {', '.join(by_month)}")
    return by_month[key]


# ── root ─────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json):
    """Solo-dev money view: revenue, spend, burn, runway, waste.

    Reads other cli-anything harnesses (stripe, hetzner, porkbun). Numbers,
    not advice. Config: ~/.cli-anything-devfinance/config.json
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def sources(st):
    """Which sources are enabled and installed."""
    cfg = _config()
    rows = []
    for name in KNOWN_SOURCES:
        mod = SOURCES[name]
        rows.append({"name": name, "exe": mod.EXE, "enabled": name in cfg.sources,
                     "installed": _which(mod.EXE) is not None,
                     "install": install_hint(name)})
    _out(st, {"data": rows, "count": len(rows)})


@cli.command()
@click.option("--source", "only", multiple=True, type=click.Choice(KNOWN_SOURCES),
              help="Only these. Repeatable. Default: enabled sources in config.")
@click.pass_obj
@handle_error
def pull(st, only):
    """Fetch every source, save a dated snapshot. One failing source doesn't stop the rest.

    An enabled source left out by --source is recorded in errors, so the
    snapshot reads as incomplete and its spend is never taken as zero.
    """
    cfg = _config()
    names = list(dict.fromkeys(only or cfg.sources))
    now = _now()
    month = now.strftime("%Y-%m")
    lines: list[Line] = []
    counts, errors = {}, {}
    for name in cfg.sources:
        if name not in names:
            errors[name] = "not pulled (left out by --source)"
    for name in names:
        try:
            got = SOURCES[name].fetch(_run, month)
        except PartialSource as e:
            got = e.lines
            errors[name] = str(e)
        except (SourceError, ValueError, KeyError, TypeError) as e:
            errors[name] = str(e)
            continue
        lines.extend(got)
        counts[name] = len(got)
    if not counts:
        raise RuntimeError("No source returned data. " + "; ".join(f"{k}: {v}" for k, v in errors.items()))
    path = save(_home(), lines, errors, now, sources=list(cfg.sources) + names)
    _out(st, {"snapshot": str(path), "month": month, "lines": len(lines),
              "by_source": counts, "errors": errors})


# ── reports ──────────────────────────────────────────────────────────


@cli.group()
def report():
    """Month, burn, runway. Estimates are flagged."""


@report.command("month")
@click.option("--month", help="YYYY-MM. Default: latest snapshot.")
@click.pass_obj
@handle_error
def report_month(st, month):
    """Revenue, spend, net for one month (latest snapshot of that month)."""
    cfg = _config()
    snap = _latest_snapshot(month)
    lines = [Line.from_dict(d) for d in snap["lines"]]
    r = month_report(lines, cfg.base_currency, cfg.fx)
    errors = _gaps(snap, cfg)
    _out(st, {"month": snap["month"], "taken_at": snap["taken_at"], **r,
              "complete": not errors, "source_errors": errors})


@report.command("burn")
@click.option("--months", type=int, default=3, show_default=True)
@click.pass_obj
@handle_error
def report_burn(st, months):
    """Average monthly revenue, spend, net over the last N months with snapshots."""
    cfg = _config()
    snaps = latest_per_month(load_all(_home()))
    if not snaps:
        raise RuntimeError("No snapshot yet. Run `cli-anything-devfinance pull` first.")
    _out(st, burn(snaps, months, cfg.base_currency, cfg.fx, cfg.sources))


@report.command("runway")
@click.option("--months", type=int, default=3, show_default=True, help="Months of burn to average.")
@click.pass_obj
@handle_error
def report_runway(st, months):
    """Months of cash left at current average net burn. Needs cash in config."""
    cfg = _config()
    if cfg.cash is None:
        raise RuntimeError('Set cash in config.json first, e.g. "cash": {"amount": "12000", "currency": "USD"}.')
    snaps = latest_per_month(load_all(_home()))
    if not snaps:
        raise RuntimeError("No snapshot yet. Run `cli-anything-devfinance pull` first.")
    b = burn(snaps, months, cfg.base_currency, cfg.fx, cfg.sources)
    cash_base, miss_cash = to_base({cfg.cash[1]: cfg.cash[0]}, cfg.base_currency, cfg.fx)
    missing = sorted(set(b["missing_fx"]) | set(miss_cash))
    out = {"base_currency": cfg.base_currency, "months_used": b["months_used"],
           "incomplete_months": b["incomplete_months"],
           "cash_base": None if cash_base is None else fmt(cash_base, cfg.base_currency),
           "avg_net_base": b["avg_net_base"], "missing_fx": missing,
           "months": None, "status": None,
           "note": "Estimate from list prices and MRR. Not financial advice."}
    if not missing and b["avg_net_base"] is not None:
        out.update(runway(cash_base, Decimal(b["avg_net_base"])))
    elif not b["months_used"] and b["incomplete_months"]:
        out["status"] = "incomplete"
        out["note"] = ("Every month in range has a failed source. Fix it and re-run pull, "
                       "or drop the source from config sources.")
    _out(st, out)


# ── waste ────────────────────────────────────────────────────────────


@cli.group()
def find():
    """Find things worth a second look."""


@find.command("unused")
@click.pass_obj
@handle_error
def find_unused(st):
    """Servers off but billed, domains about to auto-renew. Live, not from snapshot."""
    cfg = _config()
    today = _now().date()
    rows, errors = [], {}
    for name in cfg.sources:
        mod = SOURCES[name]
        if not hasattr(mod, "unused"):
            continue
        try:
            rows.extend(mod.unused(_run, today))
        except (SourceError, ValueError, KeyError, TypeError) as e:
            errors[name] = str(e)
    _out(st, {"data": rows, "count": len(rows), "errors": errors})


# ── ledger ───────────────────────────────────────────────────────────


def _firefly_currency(account_id: int) -> str:
    """Currency of a Firefly account, via cli-anything-firefly-iii accounts get."""
    res = _run(FIREFLY, ["accounts", "get", "--id", str(account_id)])
    attrs = (res.get("data") or {}).get("attributes") or {}
    code = attrs.get("currency_code") or attrs.get("primary_currency_code") or attrs.get("native_currency_code")
    if not code:
        raise RuntimeError(f"Could not read the currency of Firefly account {account_id}.")
    return str(code).upper()


@cli.group()
def ledger():
    """Push spend into Firefly III (via cli-anything-firefly-iii)."""


@ledger.command("sync")
@click.option("--firefly-account", required=True, type=int, help="Firefly asset account id that pays.")
@click.option("--month", help="YYYY-MM. Default: latest snapshot.")
@click.option("--currency", help="Only lines in this currency. Default: base_currency.")
@click.option("--dry-run", is_flag=True)
@click.option("--yes", is_flag=True, help="Confirm writes to Firefly.")
@click.option("--allow-partial", is_flag=True,
              help="Write even though a source failed in this snapshot (its spend will be missing).")
@click.pass_obj
@handle_error
def ledger_sync(st, firefly_account, month, currency, dry_run, yes, allow_partial):
    """One Firefly withdrawal per spend line. Firefly rejects duplicates, so re-runs are safe.

    A line already booked with another amount is not sent again. It is listed
    in changed_since_booked so the user can edit the Firefly transaction.
    """
    cfg = _config()
    snap = _latest_snapshot(month)
    errors = _gaps(snap, cfg)
    cur = (currency or cfg.base_currency).upper()
    planned = []
    for d in snap["lines"]:
        x = Line.from_dict(d)
        if x.kind != "spend" or x.currency != cur:
            continue
        planned.append({"description": f"{x.source} {x.item} {x.month}", "amount": fmt(x.amount, x.currency),
                        "currency": x.currency, "date": f"{x.month}-01",
                        "category": f"devfinance:{x.source}",
                        "tags": f"cli-anything-devfinance,{x.source}", "estimate": x.estimate})
    # Same line booked before with another amount (estimate moved between
    # pulls): Firefly would take it as a new withdrawal, not a duplicate.
    booked = _booked(firefly_account)
    changed = [{"description": p["description"], "booked": booked[p["description"]], "now": p["amount"]}
               for p in planned if p["description"] in booked and booked[p["description"]] != p["amount"]]
    skip = {c["description"] for c in changed}
    planned = [p for p in planned if p["description"] not in skip]
    if dry_run:
        acct_cur = _firefly_currency(firefly_account)
        _out(st, {"dry_run": True, "month": snap["month"], "currency": cur,
                  "account_currency": acct_cur, "currency_ok": acct_cur == cur,
                  "complete": not errors, "source_errors": errors,
                  "count": len(planned), "planned": planned, "changed_since_booked": changed},
             "Dry run. Nothing written to Firefly.")
        return
    if not yes:
        raise GuardError(f"Would create {len(planned)} Firefly transaction(s). "
                         "Preview with --dry-run, then re-run with --yes.")
    if errors and not allow_partial:
        raise GuardError(f"Snapshot for {snap['month']} is missing source(s): {', '.join(sorted(errors))}. "
                         "Their spend would be left out. Fix and re-run pull, or pass --allow-partial.")
    acct_cur = _firefly_currency(firefly_account)
    if acct_cur != cur:
        raise GuardError(f"Firefly account {firefly_account} is in {acct_cur}, lines are {cur}. "
                         f"The Firefly CLI can't set a currency per transaction, so amounts would be "
                         f"booked as {acct_cur}. Use an account in {cur} or --currency {acct_cur}.")
    created, dupes, failed = 0, 0, []
    for p in planned:
        args = ["transactions", "create", "--source-account", str(firefly_account),
                "--type", "withdrawal", "--date", p["date"],
                "--description", p["description"], "--amount", p["amount"],
                "--category", p["category"], "--tags", p["tags"]]
        if p["estimate"]:
            args += ["--notes", "estimate"]
        entry = {"action": "ledger.create", "account": firefly_account, "description": p["description"],
                 "amount": p["amount"], "currency": p["currency"]}
        try:
            _run(FIREFLY, args)
        except SourceError as e:
            if "duplicate" in str(e).lower():
                dupes += 1
                _audit({**entry, "result": "duplicate"})
            else:
                failed.append({"description": p["description"], "error": str(e)})
                _audit({**entry, "result": "failed", "error": str(e)})
            continue
        created += 1
        _audit({**entry, "result": "created"})
    _out(st, {"month": snap["month"], "currency": cur, "created": created,
              "skipped_duplicate": dupes, "failed": failed, "changed_since_booked": changed,
              "complete": not errors, "source_errors": errors})
    if failed and not _repl_mode:
        sys.exit(1)


@cli.group()
def audit():
    """Local log of every write this CLI sent."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    path = _home() / "audit.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if path.is_file() else []
    rows = rows[-limit:]
    _out(st, {"data": rows, "count": len(rows)})


# ── REPL ─────────────────────────────────────────────────────────────


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.devfinance.utils.repl_skin import ReplSkin

    skin = ReplSkin("devfinance", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {
        "sources": "Enabled + installed sources",
        "pull [--source S]": "Fetch + save snapshot",
        "report month|burn|runway": "Numbers",
        "find unused": "Waste candidates",
        "ledger sync --firefly-account ID": "Push spend to Firefly (--yes)",
        "audit list": "Local write log",
        "help": "This list",
        "quit": "Exit",
    }
    prefix = ["--json"] if st.get("json") else []
    while True:
        try:
            line = skin.get_input(pt_session, project_name="devfinance")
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
