#!/usr/bin/env python3
"""cli-anything-hetzner: price, create, list and delete Hetzner Cloud servers.

Usage:
    export HCLOUD_TOKEN=...
    cli-anything-hetzner --json server-type list --location nbg1
    cli-anything-hetzner --json server create web-1 --type cx22 --image ubuntu-24.04 --location nbg1 --dry-run
    cli-anything-hetzner            # REPL
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

import click

from cli_anything.hetzner import __version__
from cli_anything.hetzner.core.client import HetznerClient, HetznerError, get_token
from cli_anything.hetzner.core.guard import (
    AuditLog,
    Budget,
    GuardError,
    check_create,
    check_secret_dir,
    outcome,
    save_secret,
    write_lock,
)
from cli_anything.hetzner.core.pricing import fleet_cost, fmt, ipv4_price, type_price

_repl_mode = False
_client_factory = HetznerClient  # tests swap this for a fake


# ── state + output ───────────────────────────────────────────────────


def _home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_HETZNER_HOME") or Path.home() / ".cli-anything-hetzner")


def _audit() -> AuditLog:
    return AuditLog(_home() / "audit.jsonl")


def _budget() -> Budget:
    return Budget.load(_home() / "config.json")


def _client():
    return _client_factory(get_token())


def _d2(v: Decimal | None) -> str | None:
    return None if v is None else fmt(v, "").strip()


def _d4(v: Decimal) -> str:
    return fmt(v, "", places=4).strip()


def _currency(client) -> dict:
    """GET /pricing. Its currency labels every amount, so a reply without one
    is an error, not a blank."""
    pricing = client.request("GET", "/pricing").get("pricing")
    if not isinstance(pricing, dict) or not pricing.get("currency"):
        raise HetznerError("Hetzner /pricing reply has no currency. Can't price anything.",
                           code="bad_response")
    return pricing


def _catalog(client):
    """Priced server types by name, fetched only when called."""
    return lambda: {t["name"]: t for t in client.list_all("/server_types", "server_types")}


def _send(entry: dict, call):
    """Log pending, make the call, log ok / failed / unknown. Every write goes
    through here. If the audit log can't be written, nothing is sent."""
    _audit().append({**entry, "ok": False, "outcome": "pending"})
    try:
        res = call()
    except Exception as e:
        try:
            _audit().append({**entry, "ok": False, "outcome": outcome(e), "error": str(e)})
        except OSError:
            pass  # the pending row stays open; the call's own error is what the caller must see
        raise
    return res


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


def _rows(rows: list) -> dict:
    return {"data": rows, "count": len(rows)}


def handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError, OSError) as e:
            st = click.get_current_context().find_root().obj or {}
            if st.get("json"):
                err = {"error": str(e), "type": type(e).__name__}
                if isinstance(e, HetznerError):
                    err.update({"code": e.code, "status": e.status})
                click.echo(json.dumps(err))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _parse_labels(labels: tuple[str, ...]) -> dict:
    out = {}
    for item in labels:
        k, sep, v = item.partition("=")
        if not sep or not k:
            raise ValueError(f"Label must be k=v, got {item!r}")
        out[k] = v
    return out


def _parse_money(v: str | None) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise ValueError(f"Not a number: {v!r}") from None
    if not d.is_finite() or d <= 0:
        raise ValueError(f"Must be a number greater than 0, got {v!r}")
    return d


def _server_row(row: dict, currency: str) -> dict:
    return {**row, "monthly_gross": _d2(row["monthly_gross"]), "currency": currency}


# ── root ─────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output JSON.")
@click.version_option(__version__)
@click.pass_context
def cli(ctx, use_json):
    """Hetzner Cloud for agents: price, create, list, delete servers. Fleet cost.

    Token from HCLOUD_TOKEN. No sandbox exists: creates cost real money and
    need a budget in ~/.cli-anything-hetzner/config.json plus --yes.
    """
    ctx.ensure_object(dict)
    ctx.obj.update({"json": use_json})
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@click.pass_obj
@handle_error
def status(st):
    """Currency, VAT, server count, fleet monthly cost."""
    client = _client()
    servers = client.list_all("/servers", "servers")
    pricing = _currency(client)
    fleet = fleet_cost(servers, pricing, _catalog(client))
    b = _budget()
    _out(st, {"currency": pricing.get("currency"), "vat_rate": pricing.get("vat_rate"),
              "servers": len(fleet["servers"]),
              "fleet_monthly_gross": _d2(fleet["total_monthly_gross"]),
              "budget_set": b.max_server_monthly is not None and b.monthly_budget is not None})


# ── catalog ──────────────────────────────────────────────────────────


@cli.group("server-type")
def server_type():
    """Server sizes and prices."""


@server_type.command("list")
@click.option("--location", help="Price in this location, e.g. nbg1, fsn1, hel1, ash, hil, sin.")
@click.option("--arch", type=click.Choice(["x86", "arm"]))
@click.option("--include-deprecated", is_flag=True)
@click.pass_obj
@handle_error
def server_type_list(st, location, arch, include_deprecated):
    """Cheapest first. Without --location: each type's cheapest location."""
    client = _client()
    currency = _currency(client).get("currency")
    rows = []
    for t in client.list_all("/server_types", "server_types"):
        if t.get("deprecation") and not include_deprecated:
            continue
        if arch and t.get("architecture") != arch:
            continue
        locs = [location] if location else [p["location"] for p in t.get("prices") or []]
        priced = []
        for loc in locs:
            try:
                priced.append((type_price(t, loc), loc))
            except ValueError:
                continue
        if not priced:
            continue
        p, loc = min(priced, key=lambda x: x[0]["monthly_gross"])
        rows.append({"name": t["name"], "cores": t.get("cores"), "memory_gb": t.get("memory"),
                     "disk_gb": t.get("disk"), "arch": t.get("architecture"),
                     "cpu_type": t.get("cpu_type"), "location": loc,
                     "monthly_gross": p["monthly_gross"], "hourly_gross": p["hourly_gross"],
                     "deprecated": bool(t.get("deprecation"))})
    rows.sort(key=lambda r: r["monthly_gross"])
    for r in rows:
        r["monthly_gross"], r["hourly_gross"] = _d2(r["monthly_gross"]), _d4(r["hourly_gross"])
    out = _rows(rows)
    out["currency"] = currency
    _out(st, out, columns=["name", "cores", "memory_gb", "disk_gb", "arch", "location", "monthly_gross"])


@cli.group()
def location():
    """Data center locations."""


@location.command("list")
@click.pass_obj
@handle_error
def location_list(st):
    rows = [{"name": x.get("name"), "city": x.get("city"), "country": x.get("country"),
             "network_zone": x.get("network_zone")} for x in _client().list_all("/locations", "locations")]
    _out(st, _rows(rows), columns=["name", "city", "country"])


@cli.group()
def image():
    """OS images."""


@image.command("list")
@click.option("--arch", type=click.Choice(["x86", "arm"]))
@click.pass_obj
@handle_error
def image_list(st, arch):
    """System images (Ubuntu, Debian, ...). Use `name` for server create --image."""
    params = {"type": "system"}
    if arch:
        params["architecture"] = arch
    rows = [{"id": x.get("id"), "name": x.get("name"), "description": x.get("description"),
             "arch": x.get("architecture")} for x in _client().list_all("/images", "images", params)]
    _out(st, _rows(rows), columns=["name", "arch", "description"])


@cli.group("ssh-key")
def ssh_key():
    """SSH keys stored in the project."""


@ssh_key.command("list")
@click.pass_obj
@handle_error
def ssh_key_list(st):
    rows = [{"id": x.get("id"), "name": x.get("name"), "fingerprint": x.get("fingerprint")}
            for x in _client().list_all("/ssh_keys", "ssh_keys")]
    _out(st, _rows(rows), columns=["id", "name", "fingerprint"])


# ── servers ──────────────────────────────────────────────────────────


@cli.group()
def server():
    """List, create, delete servers."""


@server.command("list")
@click.option("--label-selector", help="e.g. env=prod")
@click.pass_obj
@handle_error
def server_list(st, label_selector):
    client = _client()
    servers = client.list_all("/servers", "servers",
                              {"label_selector": label_selector} if label_selector else None)
    pricing = _currency(client)
    rows = [_server_row(r, pricing.get("currency")) for r in fleet_cost(servers, pricing, _catalog(client))["servers"]]
    _out(st, _rows(rows), columns=["id", "name", "status", "type", "location", "ipv4", "monthly_gross"])


@server.command("create")
@click.argument("name")
@click.option("--type", "type_name", required=True, help="Server type, e.g. cx22. See server-type list.")
@click.option("--image", "image_name", required=True, help="e.g. ubuntu-24.04. See image list.")
@click.option("--location", "location_name", required=True, help="e.g. nbg1. See location list.")
@click.option("--ssh-key", "ssh_keys", multiple=True, help="Name or id. Repeatable. Without it Hetzner sets a root password.")
@click.option("--label", "labels", multiple=True, help="k=v. Repeatable.")
@click.option("--max-monthly", help="Refuse if the type costs more per month (gross).")
@click.option("--dry-run", is_flag=True, help="Show price and budget impact, create nothing.")
@click.option("--yes", is_flag=True, help="Confirm. Starts billing.")
@click.pass_obj
@handle_error
def server_create(st, name, type_name, image_name, location_name, ssh_keys, labels,
                  max_monthly, dry_run, yes):
    """Create a server. Real money: needs budget config and --yes."""
    label_map = _parse_labels(labels)
    max_flag = _parse_money(max_monthly)
    client = _client()

    types = client.request("GET", "/server_types", params={"name": type_name}).get("server_types") or []
    if not types:
        raise ValueError(f"Unknown server type {type_name!r}. See `server-type list`.")
    stype = types[0]
    if stype.get("deprecation"):
        raise ValueError(f"Server type {type_name} is deprecated. Pick another from `server-type list`.")
    price = type_price(stype, location_name)
    # One lock from reading the fleet to logging the create: a parallel create
    # can't read the same fleet total and pass monthly_budget too.
    with write_lock(_home() / "write.lock"):
        servers = client.list_all("/servers", "servers")
        pricing = _currency(client)
        currency = pricing["currency"]
        fleet = fleet_cost(servers, pricing, _catalog(client))
        # No public_net in the body -> Hetzner creates and bills a new primary IPv4.
        ip = ipv4_price(pricing, location_name)
        ipv4, ipv4_hourly = ip["monthly_gross"], ip["hourly_gross"]
        now, new = fleet["total_monthly_gross"], price["monthly_gross"] + ipv4

        body = {"name": name, "server_type": type_name, "image": image_name, "location": location_name}
        if ssh_keys:
            body["ssh_keys"] = list(ssh_keys)
        if label_map:
            body["labels"] = label_map
        budget = _budget()
        summary = {"action": "server.create", "name": name, "currency": currency,
                   "monthly_gross": _d2(new), "server_monthly_gross": _d2(price["monthly_gross"]),
                   "ipv4_monthly_gross": _d2(ipv4), "hourly_gross": _d4(price["hourly_gross"] + ipv4_hourly),
                   "server_hourly_gross": _d4(price["hourly_gross"]),
                   "ipv4_hourly_gross": _d4(ipv4_hourly),
                   "fleet_monthly_now": _d2(now), "fleet_monthly_after": _d2(now + new),
                   "monthly_budget": _d2(budget.monthly_budget), "body": body}

        try:
            check_create(budget, new, now, max_flag)
            blocked = None
        except GuardError as e:
            if not dry_run:
                raise
            blocked = str(e)
        if dry_run:
            _out(st, {"dry_run": True, "allowed": blocked is None, "blocked_by": blocked, **summary},
                 "Dry run. Nothing created.")
            return
        if not yes:
            raise GuardError(f"Creating {name} starts billing: up to {fmt(new, currency)}/month. "
                             "Re-run with --yes, or --dry-run to preview.")

        if not ssh_keys:
            check_secret_dir(_home(), name)  # root password is shown once, be sure we can store it

        entry = {"action": "server.create", "name": name, "type": type_name,
                 "location": location_name, "monthly_gross": _d2(new), "currency": currency}

        def create():
            res = client.request("POST", "/servers", body=body)
            if not (res.get("server") or {}).get("id"):
                saved = ""
                if res.get("root_password"):
                    # Shown once: keep it even though the reply is broken.
                    try:
                        saved = f" Its root password was saved to {save_secret(_home(), name, res['root_password'])}."
                    except OSError as e:
                        saved = f" Its root password could not be saved ({e}): reset it in the Hetzner Console."
                raise HetznerError("Hetzner accepted the create but sent no server id." + saved,
                                   code="bad_response", status=201)
            return res

        try:
            res = _send(entry, create)
        except HetznerError as e:
            if e.code == "uniqueness_error":
                raise HetznerError(f"A server named {name} already exists. An earlier retry may have "
                                   "created it. Check `server list` before trying again.",
                                   code=e.code, status=e.status) from e
            if outcome(e) == "unknown":
                raise HetznerError(f"{e} The server may have been created. Check `server list` "
                                   f"for {name} before retrying: Hetzner refuses a second server "
                                   "with the same name, so a retry can't double-bill.",
                                   code=e.code, status=e.status) from e
            raise
        srv = res["server"]
        # The root password is shown once: save it before anything else that
        # can fail (the audit append included), then report every failure.
        pw_file, pw_err = None, None
        if not ssh_keys and not res.get("root_password"):
            pw_err = HetznerError("Hetzner sent no root password", code="bad_response")
        try:
            pw_file = save_secret(_home(), name, res["root_password"]) if res.get("root_password") else None
        except OSError as e:
            pw_err = e
        try:
            _audit().append({**entry, "ok": True, "server_id": srv["id"]})
            audit_err = None
        except OSError as e:
            audit_err = e
    if pw_err:
        raise HetznerError(
            f"Server {name} (id {srv['id']}) was created and is billing, but its root password "
            f"could not be saved: {pw_err}. Reset it in the Hetzner Console (Rescue > Reset root password) "
            f"or delete it with `server delete --id {srv['id']} --yes`."
            + (f" The audit log could not be written either: {audit_err}." if audit_err else "")) from pw_err
    if audit_err:
        raise HetznerError(
            f"Server {name} (id {srv['id']}) was created and is billing"
            + (f", root password saved to {pw_file}" if pw_file else "")
            + f", but the audit log could not be written: {audit_err}. Its pending row stays open: "
            "fix the log, then check `server list`.") from audit_err
    _out(st, {"id": srv.get("id"), "name": srv.get("name"), "status": srv.get("status"),
              "ipv4": (((srv.get("public_net") or {}).get("ipv4")) or {}).get("ip"),
              "monthly_gross": _d2(new), "currency": currency,
              "root_password_file": str(pw_file) if pw_file else None},
         f"Created {name}. Billing started.")


def _resolve_server(client, ref: str | None, by_id: int | None) -> dict:
    """--id is exact. A bare REF is a name, or an id when no server has that name.
    A numeric REF that is both a name and another server's id is refused."""
    if by_id is not None:
        if ref:
            raise ValueError("Pass REF or --id, not both.")
        return client.request("GET", f"/servers/{by_id}")["server"]
    if not ref:
        raise ValueError("Pass a server name, or --id N.")
    named = client.list_all("/servers", "servers", {"name": ref})
    if named and ref.isdigit() and str(named[0].get("id")) != ref:
        try:
            other = client.request("GET", f"/servers/{ref}").get("server")
        except HetznerError as e:
            if e.status != 404:
                raise
            other = None
        if other:
            raise ValueError(
                f"{ref!r} is the name of server {named[0]['id']} and the id of server "
                f"{other.get('name')!r}. Pass --id N to pick one.")
    if named:
        return named[0]
    if ref.isdigit():
        return client.request("GET", f"/servers/{ref}")["server"]
    raise ValueError(f"No server named {ref!r}. See `server list`.")


@server.command("delete")
@click.argument("ref", required=False)
@click.option("--id", "by_id", type=int, help="Server id. Exact, never read as a name.")
@click.option("--dry-run", is_flag=True)
@click.option("--yes", is_flag=True, help="Confirm. Deletes the disk too.")
@click.pass_obj
@handle_error
def server_delete(st, ref, by_id, dry_run, yes):
    """Delete a server by name (REF) or --id. Disk data is gone after this."""
    client = _client()
    srv = _resolve_server(client, ref, by_id)
    summary = {"action": "server.delete", "id": srv["id"], "name": srv["name"],
               "saves_monthly": None, "currency": None}
    try:
        pricing = _currency(client)
        row = fleet_cost([srv], pricing, _catalog(client))["servers"][0]
        summary.update(saves_monthly=_d2(row["monthly_gross"]), currency=pricing["currency"])
    except (RuntimeError, ValueError, KeyError) as e:
        if dry_run:
            raise
        # The savings figure is informational: never let it block stopping a billed server.
        summary["pricing_error"] = str(e)
    if dry_run:
        _out(st, {"dry_run": True, **summary}, "Dry run. Nothing deleted.")
        return
    if not yes:
        raise GuardError(f"Deleting {srv['name']} ({srv['id']}) destroys its disk. "
                         "Re-run with --yes.")
    entry = {"action": "server.delete", "server_id": srv["id"], "name": srv["name"]}
    try:
        res = _send(entry, lambda: client.request("DELETE", f"/servers/{srv['id']}"))
    except HetznerError as e:
        if outcome(e) == "unknown":
            raise HetznerError(f"{e} The delete of {srv['name']} (id {srv['id']}) may have gone "
                               "through. Check `server list` before retrying.",
                               code=e.code, status=e.status) from e
        raise
    try:
        _audit().append({**entry, "ok": True})
    except OSError as e:
        raise HetznerError(
            f"Hetzner accepted the delete of {srv['name']} (id {srv['id']}), but the audit log "
            f"could not be written: {e}. Its pending row stays open: fix the log, then check "
            "`server list`.") from e
    _out(st, {**summary, "action_status": (res.get("action") or {}).get("status")},
         f"Deleting {srv['name']}.")


# ── report + audit ───────────────────────────────────────────────────


@cli.group()
def report():
    """Cost numbers."""


@report.command("cost")
@click.pass_obj
@handle_error
def report_cost(st):
    """Fleet monthly cost (upper bound), budget left, servers off but still billed."""
    client = _client()
    servers = client.list_all("/servers", "servers")
    pricing = _currency(client)
    fleet = fleet_cost(servers, pricing, _catalog(client))
    budget = _budget()
    left = None if budget.monthly_budget is None else budget.monthly_budget - fleet["total_monthly_gross"]
    _out(st, {
        "currency": pricing.get("currency"),
        "total_monthly_gross": _d2(fleet["total_monthly_gross"]),
        "total_monthly_net": _d2(fleet["total_monthly_net"]),
        "monthly_budget": _d2(budget.monthly_budget),
        "budget_left": _d2(left),
        "off_but_billed": [{"id": s["id"], "name": s["name"], "monthly_gross": _d2(s["monthly_gross"])}
                           for s in fleet["servers"] if s["status"] == "off"],
        "servers": [_server_row(s, pricing.get("currency")) for s in fleet["servers"]],
    })


@cli.group()
def audit():
    """Local log of every write this CLI sent."""


@audit.command("list")
@click.option("--limit", type=int, default=50, show_default=True)
@click.pass_obj
@handle_error
def audit_list(st, limit):
    _out(st, _rows(_audit().read(limit=limit)), columns=["ts", "action", "name", "ok"])


# ── REPL ─────────────────────────────────────────────────────────────


@cli.command()
@click.pass_obj
def repl(st):
    """Interactive mode (default when no command given)."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.hetzner.utils.repl_skin import ReplSkin

    skin = ReplSkin("hetzner", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    commands = {
        "status": "Currency, fleet cost",
        "server-type list [--location L]": "Sizes + prices, cheapest first",
        "location list | image list | ssh-key list": "Catalog",
        "server list": "Your servers + monthly cost",
        "server create NAME --type --image --location": "Create (budget + --yes)",
        "server delete ID|NAME": "Delete (--yes)",
        "report cost": "Fleet cost vs budget",
        "audit list": "Local write log",
        "help": "This list",
        "quit": "Exit",
    }
    prefix = ["--json"] if st.get("json") else []
    while True:
        try:
            line = skin.get_input(pt_session, project_name="hetzner")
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
