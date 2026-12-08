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

import calendar
import functools
import json
import os
import re
import shlex
import shutil
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import click

from cli_anything.devfinance import __version__
from cli_anything.devfinance.core import ledger as led
from cli_anything.devfinance.core.config import BILLED_SOURCES, KNOWN_SOURCES, Config
from cli_anything.devfinance.core.coverage import CONTRACT_ERRORS, collect, gaps
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import fmt
from cli_anything.devfinance.core.reports import burn, month_report, project_report, runway, to_base
from cli_anything.devfinance.core.runner import SourceError, install_hint, run_cli
from cli_anything.devfinance.core.snapshots import latest_per_month, load_all, save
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
                     "install": install_hint(mod.EXE.replace("cli-anything-", ""))})
    _out(st, {"data": rows, "count": len(rows)})


@cli.command()
@click.option("--source", "only", multiple=True, type=click.Choice(KNOWN_SOURCES),
              help="Only these. Repeatable. Default: enabled sources in config.")
@click.option("--month", "past", help="YYYY-MM, a past month: re-fetch its billed sources "
                                     "(aws, openai, github, vercel) into that month's snapshot.")
@click.pass_obj
@handle_error
def pull(st, only, past):
    """Fetch every source, save a dated snapshot. One failing source doesn't stop the rest.

    An enabled source left out by --source is recorded in errors, so the
    snapshot reads as incomplete and its spend is never taken as zero.
    """
    cfg = _config()
    names = list(dict.fromkeys(only or cfg.sources))
    now = _now()
    month = now.strftime("%Y-%m")
    if past is not None:
        return _pull_past(st, cfg, names, past, month, now)
    records = {n: {"status": "not_pulled", "error": "left out by --source", "lines": 0}
               for n in cfg.sources if n not in names}
    lines: list[Line] = []
    for name in names:
        r = collect(name, lambda: _fetch(name, month, cfg))
        records[name] = r.record()
        lines.extend(r.lines)
    if not any(r["status"] in ("ok", "partial") for r in records.values()):
        raise RuntimeError("No source returned data. " + "; ".join(
            f"{k}: {v['error']}" for k, v in records.items()))
    path = save(_home(), lines, records, now)
    snap = {"sources": records}
    _out(st, {"snapshot": str(path), "month": month, "lines": len(lines),
              "by_source": {n: r["lines"] for n, r in records.items() if r["status"] in ("ok", "partial")},
              "sources": dict(sorted(records.items())), "errors": gaps(snap, cfg.sources)})


def _pull_past(st, cfg: Config, names: list, past: str, current: str, now: datetime):
    """Billed sources re-fetched for a closed month, merged into its latest
    snapshot. The other sources only report "now", so their lines stay as
    pulled during that month."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", past):
        raise ValueError(f"--month must be YYYY-MM, got {past!r}")
    if past >= current:
        raise ValueError(f"--month {past}: only a past month (before {current}). Use plain `pull` for this one.")
    billed = [n for n in names if n in BILLED_SOURCES and n in cfg.sources]
    if not billed:
        raise ValueError("No billed source to re-fetch. --month works for enabled aws, openai, github, vercel.")
    base = latest_per_month(load_all(_home())).get(past)
    if base is None:
        raise RuntimeError(f"No snapshot for {past}. Stripe, Hetzner, Porkbun only report now, so a past "
                           "month can't be built from scratch.")
    records = dict(base["sources"]) if isinstance(base.get("sources"), dict) else {}
    if not records:
        raise RuntimeError(f"Snapshot for {past} is too old to merge into (no per-source status). Pull again.")
    lines = [Line.from_dict(d) for d in base["lines"] if d["source"] not in billed]
    for name in billed:
        r = collect(name, lambda: _fetch(name, past, cfg))
        records[name] = r.record()
        lines.extend(r.lines)
    path = save(_home(), lines, records, now, month=past)
    _out(st, {"snapshot": str(path), "month": past, "refetched": billed, "lines": len(lines),
              "sources": dict(sorted(records.items())), "errors": gaps({"sources": records}, cfg.sources)})


def _fetch(name: str, month: str, cfg: Config) -> list:
    if name == "github":
        return SOURCES[name].fetch(_run, month, cfg.github)
    if name == "stripe":
        return SOURCES[name].fetch(_run, month, cfg.stripe_live)
    return SOURCES[name].fetch(_run, month)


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
    errors = gaps(snap, cfg.sources)
    _out(st, {"month": snap["month"], "taken_at": snap["taken_at"], **r,
              "complete": not errors, "source_errors": errors})


@report.command("project")
@click.option("--month", help="YYYY-MM. Default: latest snapshot.")
@click.pass_obj
@handle_error
def report_project(st, month):
    """Revenue, spend, net per project for one month. Mapping rules: core/projects.py."""
    cfg = _config()
    snap = _latest_snapshot(month)
    lines = [Line.from_dict(d) for d in snap["lines"]]
    r = project_report(lines, cfg.base_currency, cfg.fx, cfg.projects)
    errors = gaps(snap, cfg.sources)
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
           "avg_net_base": b["avg_net_base"], "missing_fx": missing, "estimate": b["estimate"],
           "months": None, "status": None,
           "note": "Estimate from list prices and MRR. Not financial advice."}
    if not missing and b["avg_net_exact"] is not None:
        out.update(runway(cash_base, Decimal(b["avg_net_exact"])))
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
        r = collect(name, lambda: mod.unused(_run, today))
        rows.extend(r.lines)
        if r.error:
            errors[name] = r.error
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
    """One Firefly withdrawal per spend line. Reads what is already booked in
    Firefly first: new lines are created, changed amounts are updated, the
    rest is left alone. Safe to re-run, from any machine. Rules in core/ledger.py.
    """
    cfg = _config()
    snap = _latest_snapshot(month)
    errors = gaps(snap, cfg.sources)
    cur = (currency or cfg.base_currency).upper()
    planned = []
    for d in snap["lines"]:
        x = Line.from_dict(d)
        if x.kind != "spend" or x.currency != cur:
            continue
        planned.append({"description": led.description(x), "amount": fmt(x.amount, x.currency),
                        "currency": x.currency, "date": f"{x.month}-01",
                        "category": f"devfinance:{x.source}",
                        "tags": f"{led.TAG},{x.source}", "estimate": x.estimate})
    acct_cur = _firefly_currency(firefly_account)
    todo = led.plan(planned, _firefly_booked(firefly_account, snap["month"]))
    summary = {"month": snap["month"], "currency": cur, "account_currency": acct_cur,
               "currency_ok": acct_cur == cur, "complete": not errors, "source_errors": errors,
               "create": todo["create"], "update": todo["update"],
               "unchanged": len(todo["unchanged"]), "conflicts": todo["conflicts"],
               "orphans": todo["orphans"]}
    if dry_run:
        _out(st, {"dry_run": True, **summary}, "Dry run. Nothing written to Firefly.")
        return
    if not yes:
        raise GuardError(f"Would create {len(todo['create'])} and update {len(todo['update'])} "
                         "Firefly transaction(s). Preview with --dry-run, then re-run with --yes.")
    if errors and not allow_partial:
        raise GuardError(f"Snapshot for {snap['month']} is missing source(s): {', '.join(sorted(errors))}. "
                         "Their spend would be left out. Fix and re-run pull, or pass --allow-partial.")
    if acct_cur != cur:
        raise GuardError(f"Firefly account {firefly_account} is in {acct_cur}, lines are {cur}. "
                         f"The Firefly CLI can't set a currency per transaction, so amounts would be "
                         f"booked as {acct_cur}. Use an account in {cur} or --currency {acct_cur}.")
    created, updated, dupes, failed = 0, 0, 0, []
    for p in todo["create"]:
        args = ["transactions", "create", "--source-account", str(firefly_account),
                "--type", "withdrawal", "--date", p["date"],
                "--description", p["description"], "--amount", p["amount"],
                "--category", p["category"], "--tags", p["tags"]]
        if p["estimate"]:
            args += ["--notes", "estimate"]
        res = _firefly_write("ledger.create", firefly_account, p, args, failed)
        if res == "ok":
            created += 1
        elif res == "duplicate":
            dupes += 1
    for p in todo["update"]:
        args = ["transactions", "update", "--id", p["id"], "--amount", p["amount"]]
        if _firefly_write("ledger.update", firefly_account, p, args, failed) == "ok":
            updated += 1
    done = {k: v for k, v in summary.items() if k not in ("create", "update")}
    _out(st, {**done, "created": created, "updated": updated, "skipped_duplicate": dupes,
              "failed": failed})
    if failed and not _repl_mode:
        sys.exit(1)


def _firefly_booked(account_id: int, month: str) -> dict:
    """Withdrawals already in Firefly for this account and month, all pages.
    Can't read them → error before any write, never a blind create."""
    year, mon = (int(x) for x in month.split("-"))
    last = calendar.monthrange(year, mon)[1]
    pages, page = [], 1
    while True:
        res = _run(FIREFLY, ["transactions", "list", "--start", f"{month}-01",
                             "--end", f"{month}-{last:02d}", "--type", "withdrawal",
                             "--source-account", str(account_id), "--limit", "500",
                             "--page", str(page)])
        pages.append(res)
        total = int((((res.get("meta") or {}).get("pagination") or {}).get("total_pages")) or 1)
        if page >= total:
            break
        page += 1
    try:
        return led.booked_from_firefly(pages, account_id)
    except CONTRACT_ERRORS as e:
        raise SourceError(FIREFLY, f"unexpected transactions list output: {type(e).__name__}: {e}") from None


def _firefly_write(action: str, account_id: int, p: dict, args: list, failed: list) -> str:
    """One Firefly write + audit row. Returns ok, duplicate or failed."""
    entry = {"action": action, "account": account_id, "description": p["description"],
             "amount": p["amount"], "currency": p["currency"], **({"id": p["id"]} if "id" in p else {})}
    try:
        _run(FIREFLY, args)
    except SourceError as e:
        if action == "ledger.create" and "duplicate" in str(e).lower():
            _audit({**entry, "result": "duplicate"})
            return "duplicate"
        failed.append({"description": p["description"], "error": str(e)})
        _audit({**entry, "result": "failed", "error": str(e)})
        return "failed"
    _audit({**entry, "result": "ok"})
    return "ok"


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
        "report month|project|burn|runway": "Numbers",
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
