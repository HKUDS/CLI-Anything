#!/usr/bin/env python3
"""TP-Link CLI — control a TP-Link Archer router (AX20 and friends) over the LAN.

Usage:
    cli-anything-tplink detect
    cli-anything-tplink auth test
    cli-anything-tplink status
    cli-anything-tplink clients list --kind wifi
    cli-anything-tplink wifi off --network guest --band 5g
    cli-anything-tplink            # Interactive REPL
"""
from __future__ import annotations

import functools
import json
import shlex
import sys

import click

from cli_anything.tplink.core import router as ops
from cli_anything.tplink.utils.tplink_backend import (
    CONFIG_KEYS,
    available_clients,
    coerce_config_value,
    detect as backend_detect,
    load_config,
    redact,
    resolve_settings,
    router_session,
    save_config,
)

_json_output = False
_repl_mode = False
_overrides: dict = {}


def _settings() -> dict:
    return resolve_settings(_overrides)


# ── Output helpers ─────────────────────────────────────────────────────


def output(data, message: str = "", columns: list[str] | None = None):
    if _json_output:
        click.echo(json.dumps(data, indent=2, default=str))
        return
    if message:
        click.echo(message)
    if isinstance(data, list) and columns and all(isinstance(d, dict) for d in data):
        _print_table(data, columns)
    elif isinstance(data, dict):
        _print_dict(data)
    elif isinstance(data, list):
        _print_list(data)
    else:
        click.echo(str(data))


def _print_table(rows: list[dict], columns: list[str]):
    if not rows:
        click.echo("  (none)")
        return
    cells = [[("" if r.get(c) is None else str(r.get(c))) for c in columns] for r in rows]
    widths = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(columns)]
    click.echo("  ".join(c.upper().ljust(w) for c, w in zip(columns, widths)))
    for row in cells:
        click.echo("  ".join(v.ljust(w) for v, w in zip(row, widths)))


def _print_dict(d: dict, indent: int = 0):
    prefix = "  " * indent
    for k, v in d.items():
        if isinstance(v, dict):
            click.echo(f"{prefix}{k}:")
            _print_dict(v, indent + 1)
        elif isinstance(v, list):
            click.echo(f"{prefix}{k}:")
            _print_list(v, indent + 1)
        else:
            click.echo(f"{prefix}{k}: {v}")


def _print_list(items: list, indent: int = 0):
    prefix = "  " * indent
    if not items:
        click.echo(f"{prefix}(none)")
    for i, item in enumerate(items):
        if isinstance(item, dict):
            click.echo(f"{prefix}[{i}]")
            _print_dict(item, indent + 1)
        else:
            click.echo(f"{prefix}- {item}")


def handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError) as e:
            if _json_output:
                click.echo(json.dumps({"error": str(e), "type": type(e).__name__}))
            else:
                click.echo(f"Error: {e}", err=True)
            if not _repl_mode:
                sys.exit(1)

    return wrapper


def _run(fn, *args, **kwargs):
    """Open a router session, run one core op, log out."""
    with router_session(_settings()) as r:
        return fn(r, *args, **kwargs)


def _confirm(action: str, yes: bool):
    if yes:
        return
    if _json_output or not sys.stdin.isatty():
        raise ValueError(f"Refusing to {action} without --yes in non-interactive mode")
    if not click.confirm(f"Really {action}?", default=False):
        raise ValueError("Cancelled")


# ── Root ───────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output as JSON")
@click.option("--host", default=None, help="Router address (default 192.168.0.1)")
@click.option("--username", default=None, help="Router username (default admin)")
@click.option("--password", default=None, help="Router password (prefer TPLINK_PASSWORD env)")
@click.option("--client", "client_name", default=None, help="Library client class, or 'auto'")
@click.pass_context
def cli(ctx, use_json, host, username, password, client_name):
    """TP-Link router CLI — status, clients, Wi-Fi, DHCP and more."""
    global _json_output, _overrides
    _json_output = use_json
    _overrides = {"host": host, "username": username, "password": password, "client": client_name}
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


# ── Discovery / auth ───────────────────────────────────────────────────


@cli.command("detect")
@click.option("--login", is_flag=True,
              help="If ambiguous, try each candidate with one login (needs password)")
@click.option("--save", is_flag=True, help="Save the detected client to config")
@handle_error
def detect_cmd(login, save):
    """Identify the router type. Without --login no password is sent."""
    from cli_anything.tplink.utils.tplink_backend import candidate_clients, probe

    s = _settings()
    result = backend_detect(s["host"], bool(s.get("verify_ssl", True)), int(s.get("timeout", 30)))
    candidates = candidate_clients(result)
    result["candidates"] = candidates
    if login:
        result.update(probe(s, candidates))
    elif not result.get("client_name") and candidates:
        result["hint"] = "Ambiguous; rerun with --login --save (one login per candidate)."
    if save and result.get("client_name"):
        cfg = load_config()
        cfg["client"] = result["client_name"]
        save_config(cfg)
        result["saved"] = True
    output(result, f"Router at {s['host']}")


@cli.command("clients-supported")
@handle_error
def clients_supported():
    """List library client classes usable with --client."""
    output(["auto", *available_clients()], "Supported clients")


@cli.group()
def auth():
    """Authentication."""


@auth.command("test")
@handle_error
def auth_test():
    """Log in, read firmware info, log out."""
    result = _run(ops.info)
    output({"ok": True, **result}, "Login OK")


# ── Info & status ──────────────────────────────────────────────────────


@cli.command("info")
@handle_error
def info_cmd():
    """Model, hardware and firmware version."""
    output(_run(ops.info), "Router")


@cli.command("status")
@click.option("--devices", is_flag=True, help="Include connected devices")
@handle_error
def status_cmd(devices):
    """WAN/LAN addresses, CPU/memory, client counts, Wi-Fi state."""
    output(_run(ops.status, include_devices=devices), "Status")


@cli.command("wan")
@handle_error
def wan_cmd():
    """WAN/LAN IPv4 details (IP, gateway, DNS, netmask)."""
    output(_run(ops.wan), "IPv4")


# ── Clients ────────────────────────────────────────────────────────────


@cli.group("clients")
def clients_group():
    """Connected devices."""


@clients_group.command("list")
@click.option("--kind", type=click.Choice(ops.CLIENT_KINDS), default="all")
@handle_error
def clients_list(kind):
    """List connected devices."""
    result = _run(ops.clients, kind=kind)
    output(result, f"Clients ({len(result)})", columns=["hostname", "ipaddr", "macaddr", "type", "signal"])


# ── Devices (merged inventory) ─────────────────────────────────────────


def _address_label(r: dict) -> str:
    src = r.get("address_source")
    if src == "reserved":
        return "reserved"
    if src == "dhcp":
        return f"DHCP ({r['lease_remaining']} left)" if r.get("lease_remaining") else "DHCP"
    return "static/unknown" if r.get("online") else "reservation"


@cli.group("devices", invoke_without_command=True)
@click.option("--offline", is_flag=True, help="Also list devices known only from leases/reservations")
@click.option("--sort", type=click.Choice(["ip", "name", "traffic", "online"]), default="ip")
@click.option("--vendors/--no-vendors", default=True, help="Look up manufacturers (offline list)")
@click.pass_context
@handle_error
def devices_group(ctx, offline, sort, vendors):
    """Every device the router knows: clients + DHCP leases + reservations + vendor."""
    if ctx.invoked_subcommand is not None:
        return
    from cli_anything.tplink.core import devices as dev

    db = dev.load_vendor_db() if vendors else None
    result = _run(dev.inventory, vendor_db=db, include_offline=offline, sort=sort)
    if not vendors:
        result["warnings"] = [w for w in result["warnings"] if "vendor list" not in w]
    if _json_output:
        output(result)
        return
    rows = [{**r,
             "hostname": r["hostname"] or "(no name)",
             "vendor": r["vendor"] or "",
             "status": "online" if r["online"] else "offline",
             "address": _address_label(r),
             "notes": "; ".join(r["notes"])} for r in result["devices"]]
    cols = ["ipaddr", "hostname", "macaddr"] + (["vendor"] if vendors else [])
    cols += (["status"] if offline else []) + ["online_for", "traffic", "address", "notes"]
    title = f"Devices: {result['online']} online" + (f", {result['offline']} offline" if offline else "")
    output(rows, title, columns=cols)
    for w in result["warnings"]:
        click.echo(f"Note: {w}", err=True)


@devices_group.command("update-vendors")
@click.option("--from", "source", default=None,
              help="Local manuf file or URL (default: Wireshark's public list)")
@handle_error
def devices_update_vendors(source):
    """Download the public MAC vendor list for offline lookups. Sends no MACs."""
    from cli_anything.tplink.core import devices as dev
    try:
        result = dev.download_vendor_db(source=source)
    except (OSError, ImportError) as e:
        raise RuntimeError(f"Could not get vendor list: {e}")
    except Exception as e:  # requests errors
        raise RuntimeError(f"Could not download vendor list: {e}")
    output(result, "Vendor list installed")


# ── Wi-Fi ──────────────────────────────────────────────────────────────


@cli.group()
def wifi():
    """Wi-Fi networks."""


_network_opt = click.option("--network", type=click.Choice(ops.NETWORKS), default="host",
                            help="host (main) or guest network")
_band_opt = click.option("--band", type=click.Choice(ops.BANDS), required=True)


@wifi.command("list")
@handle_error
def wifi_list():
    """On/off state of every Wi-Fi network."""
    output(_run(ops.wifi_overview), "Wi-Fi networks", columns=["network", "band", "enabled"])


@wifi.command("get")
@_network_opt
@_band_opt
@click.option("--show-password", is_flag=True, help="Show the Wi-Fi password")
@handle_error
def wifi_get(network, band, show_password):
    """SSID, encryption and channel for one network."""
    output(_run(ops.wifi_get, network, band, show_password=show_password), f"{network} {band}")


def _wifi_toggle(enable: bool):
    @_network_opt
    @click.option("--band", type=click.Choice(ops.BANDS), multiple=True, required=True,
                  help="Band(s) to change; repeat for several")
    @handle_error
    def cmd(network, band):
        results = []
        with router_session(_settings()) as r:
            for b in band:
                results.append(ops.wifi_set(r, network, b, enable))
        output(results, f"Wi-Fi {'enabled' if enable else 'disabled'}", columns=["network", "band", "enabled"])
    return cmd


wifi.command("on", help="Turn a Wi-Fi network on.")(_wifi_toggle(True))
wifi.command("off", help="Turn a Wi-Fi network off.")(_wifi_toggle(False))


# ── DHCP ───────────────────────────────────────────────────────────────


@cli.group()
def dhcp():
    """DHCP leases and address reservations."""


@dhcp.command("leases")
@handle_error
def dhcp_leases():
    """Current DHCP leases."""
    result = _run(ops.dhcp_leases)
    output(result, f"Leases ({len(result)})", columns=["hostname", "ipaddr", "macaddr", "lease_time"])


@dhcp.group("reservations")
def reservations():
    """Static IP reservations."""


@reservations.command("list")
@handle_error
def reservations_list():
    """List reservations."""
    result = _run(ops.reservations)
    output(result, f"Reservations ({len(result)})", columns=["hostname", "ipaddr", "macaddr", "enabled"])


@reservations.command("add")
@click.argument("mac")
@click.argument("ip")
@click.option("--comment", default="")
@handle_error
def reservations_add(mac, ip, comment):
    """Reserve IP for MAC."""
    output(_run(ops.reservation_add, mac, ip, comment), "Reservation added")


@reservations.command("update")
@click.argument("mac")
@click.option("--ip", default=None, help="New reserved IP")
@click.option("--comment", default=None, help="New name/comment")
@click.option("--enable/--disable", "enable", default=None)
@handle_error
def reservations_update(mac, ip, comment, enable):
    """Change the reservation for MAC (verified after writing)."""
    output(_run(ops.reservation_update, mac, ip=ip, comment=comment, enable=enable), "Reservation updated")


@reservations.command("delete")
@click.argument("mac")
@click.option("--yes", is_flag=True, help="Skip confirmation")
@handle_error
def reservations_delete(mac, yes):
    """Remove the reservation for MAC."""
    _confirm(f"delete the reservation for {mac}", yes)
    output(_run(ops.reservation_delete, mac), "Reservation deleted")


# ── Port forwarding / access control ───────────────────────────────────


@cli.group("port-forwards", invoke_without_command=True)
@click.pass_context
def port_forwards_group(ctx):
    """Port-forwarding rules (lists them when run alone)."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(port_forwards_list)


@port_forwards_group.command("list")
@handle_error
def port_forwards_list():
    """List port-forwarding rules."""
    result = _run(ops.port_forwards)
    output(result, f"Port forwards ({len(result)})",
           columns=["name", "ipaddr", "external_port", "internal_port", "protocol", "enabled"])


@port_forwards_group.command("update")
@click.argument("name")
@click.option("--ip", default=None, help="New internal IP")
@click.option("--enable/--disable", "enable", default=None)
@handle_error
def port_forwards_update(name, ip, enable):
    """Change a rule's target IP or on/off state (verified after writing)."""
    output(_run(ops.port_forward_update, name, ip=ip, enable=enable), "Port forward updated")


@cli.group()
def access():
    """Access control (block/unblock devices)."""


@access.command("blocked")
@handle_error
def access_blocked():
    """List blocked devices."""
    result = _run(ops.blocked_devices)
    output(result, f"Blocked ({len(result)})", columns=["hostname", "macaddr"])


@access.command("block")
@click.argument("mac")
@click.option("--name", default="")
@handle_error
def access_block(mac, name):
    """Block a device by MAC."""
    output(_run(ops.block, mac, name), "Blocked")


@access.command("unblock")
@click.argument("mac")
@handle_error
def access_unblock(mac):
    """Unblock a device by MAC."""
    output(_run(ops.unblock, mac), "Unblocked")


# ── System ─────────────────────────────────────────────────────────────


@cli.command("reboot")
@click.option("--yes", is_flag=True, help="Skip confirmation")
@handle_error
def reboot_cmd(yes):
    """Reboot the router (drops everyone's connection)."""
    _confirm("reboot the router", yes)
    output(_run(ops.reboot), "Reboot requested")


# ── Config ─────────────────────────────────────────────────────────────


@cli.group()
def config():
    """CLI configuration (~/.config/cli-anything-tplink/config.json)."""


@config.command("set")
@click.argument("key", type=click.Choice(CONFIG_KEYS))
@click.argument("value", required=False)
@handle_error
def config_set(key, value):
    """Set a config value. Omit VALUE for password to be prompted."""
    if value is None:
        if key != "password":
            raise ValueError("VALUE is required")
        if _json_output or not sys.stdin.isatty():
            raise ValueError("Pass the password as VALUE, or set TPLINK_PASSWORD instead")
        value = click.prompt("Router password", hide_input=True, confirmation_prompt=True)
    cfg = load_config()
    cfg[key] = coerce_config_value(key, value)
    save_config(cfg)
    output({"key": key, "value": "********" if key == "password" else cfg[key]}, "Saved")


@config.command("unset")
@click.argument("key", type=click.Choice(CONFIG_KEYS))
@handle_error
def config_unset(key):
    """Remove a config value."""
    cfg = load_config()
    cfg.pop(key, None)
    save_config(cfg)
    output({"key": key, "removed": True}, "Removed")


@config.command("show")
@handle_error
def config_show():
    """Show effective settings (password redacted)."""
    output(redact(_settings()), "Effective settings")


# ── REPL ───────────────────────────────────────────────────────────────


@cli.command("repl", hidden=True)
def repl():
    """Interactive REPL."""
    global _repl_mode
    _repl_mode = True
    from cli_anything.tplink.utils.repl_skin import ReplSkin

    skin = ReplSkin("tplink", version="1.0.0")
    skin.print_banner()
    pt_session = skin.create_prompt_session()

    commands = {
        "detect [--save]": "Identify router type (no password sent)",
        "auth test": "Check login",
        "info": "Model and firmware",
        "status [--devices]": "Router status",
        "wan": "IPv4 WAN/LAN details",
        "clients list [--kind wifi|wired|guest]": "Connected devices",
        "devices [--offline] [--sort ip|name|traffic|online]": "Full inventory with vendors",
        "devices update-vendors": "Download MAC vendor list",
        "wifi list": "On/off state of all networks",
        "wifi get --band 5g [--network guest]": "One network's settings",
        "wifi on|off --band 2g [--band 5g] [--network guest]": "Toggle Wi-Fi",
        "dhcp leases": "DHCP leases",
        "dhcp reservations list|add|delete": "Static IPs",
        "port-forwards": "Port-forwarding rules",
        "access blocked|block|unblock": "Access control",
        "reboot": "Reboot router",
        "config set|unset|show": "Configuration",
        "help": "Show this help",
        "quit / exit": "Exit",
    }

    while True:
        try:
            line = skin.get_input(pt_session, context="tplink")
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
            parts = shlex.split(line)
        except ValueError as e:
            skin.error(f"Parse error: {e}")
            continue
        try:
            cli.main(parts, standalone_mode=False)
        except SystemExit:
            pass
        except click.exceptions.UsageError as e:
            skin.error(str(e))
        except click.exceptions.Abort:
            pass
        except Exception as e:
            skin.error(str(e))


def main():
    cli()


if __name__ == "__main__":
    main()
