"""Click command groups that map to OpenSimulator console commands.

Every command here ultimately calls :meth:`OpenSimConsole.run` with a console
command string. The mapping is 1:1 with the commands documented in the
OpenSimulator console reference; the console is the source of truth for what
each string does, not this file.
"""

import json

import click

from cli_anything.opensimulator.core import emit_result
from cli_anything.opensimulator.utils import OpenSimConsole


def _cfg(ctx):
    return ctx.ensure_object(dict)


def _run(ctx, command, redacted_command=None):
    cfg = _cfg(ctx)
    console = OpenSimConsole(
        url=cfg.get("url"),
        user=cfg.get("user"),
        password=cfg.get("password"),
    )
    return console.run(command, redacted_command=redacted_command)


def _emit(ctx, result):
    emit_result(result, _cfg(ctx).get("json", False))


@click.group(name="server")
def server_group():
    """Server status and lifecycle."""


@server_group.command("ping")
@click.pass_context
def server_ping(ctx):
    """Check connectivity to the REST console."""
    cfg = _cfg(ctx)
    try:
        console = OpenSimConsole(
            url=cfg.get("url"), user=cfg.get("user"), password=cfg.get("password")
        )
        console._start_session()  # noqa: prove reachability + auth
    except Exception as exc:
        raise click.ClickException("OpenSim console unreachable: %s" % exc)
    if cfg.get("json"):
        click.echo(json.dumps({"ok": True, "url": cfg.get("url")}))
    else:
        click.echo("ok: connected to %s" % cfg.get("url"))


@server_group.command("version")
@click.pass_context
def server_version(ctx):
    """Show the simulator version."""
    _emit(ctx, _run(ctx, "show version"))


@server_group.command("info")
@click.pass_context
def server_info(ctx):
    """Show simulator info."""
    _emit(ctx, _run(ctx, "show info"))


@server_group.command("uptime")
@click.pass_context
def server_uptime(ctx):
    """Show simulator uptime."""
    _emit(ctx, _run(ctx, "show uptime"))


@server_group.command("stats")
@click.pass_context
def server_stats(ctx):
    """Show inventory/simulator statistics."""
    _emit(ctx, _run(ctx, "show stats"))


@server_group.command("scene")
@click.pass_context
def server_scene(ctx):
    """Dump the current scene graph (debug)."""
    _emit(ctx, _run(ctx, "show scene"))


@server_group.group("log-level")
def log_level_group():
    """Get or set the console log level."""


@log_level_group.command("get")
@click.pass_context
def log_level_get(ctx):
    _emit(ctx, _run(ctx, "get log level"))


@log_level_group.command("set")
@click.argument("level")
@click.pass_context
def log_level_set(ctx, level):
    """Set the log level, e.g. 'debug', 'info', 'warn', 'error'."""
    _emit(ctx, _run(ctx, "set log level %s" % level))


@server_group.command("shutdown")
@click.option("--yes", is_flag=True, help="Skip the confirmation prompt.")
@click.pass_context
def server_shutdown(ctx, yes):
    """Shut down the simulator (with confirmation)."""
    if not yes:
        click.confirm("Really shut down the simulator?", abort=True)
    _emit(ctx, _run(ctx, "shutdown"))


@click.group(name="region")
def region_group():
    """Region management."""


@region_group.command(name="list")
@click.pass_context
def region_list(ctx):
    """List regions."""
    _emit(ctx, _run(ctx, "show regions"))


@region_group.command("show")
@click.argument("name")
@click.pass_context
def region_show(ctx, name):
    """Show one region by name."""
    _emit(ctx, _run(ctx, "show region %s" % name))


@region_group.command("create")
@click.argument("name")
@click.argument("region_file")
@click.option("--estate", default=None, help="Estate name to attach the region to.")
@click.pass_context
def region_create(ctx, name, region_file, estate):
    """Create a region from an OpenSimulator region XML file."""
    extra = (" estate %s" % estate) if estate else ""
    _emit(ctx, _run(ctx, "create region %s \"%s\"%s" % (name, region_file, extra)))


@region_group.command("delete")
@click.argument("name")
@click.pass_context
def region_delete(ctx, name):
    """Delete a region by name."""
    _emit(ctx, _run(ctx, "delete region %s" % name))


@region_group.command("restart")
@click.argument("name")
@click.pass_context
def region_restart(ctx, name):
    """Restart (reload) a region by name."""
    _emit(ctx, _run(ctx, "restart region %s" % name))


@click.group(name="object")
def object_group():
    """Scene-object inspection and editing.

    Note: the OpenSimulator console has no command that creates a prim from
    scratch; objects are inspected, edited and deleted here, and created by
    other tools (viewers, scripts) instead.
    """


@object_group.command("show")
@click.option("--id", "by_id", metavar="UUID")
@click.option("--name", "by_name", metavar="NAME")
@click.option("--owner", "by_owner", metavar="UUID")
@click.option("--pos", "pos_bounds", nargs=2, metavar="VEC",
              help="Min/max position vectors (angle-bracket form), e.g. --pos '<0,0,0>' '<256,256,256>'.")
@click.pass_context
def object_show(ctx, by_id, by_name, by_owner, pos_bounds):
    """Find and show objects by a selector."""
    if by_id:
        cmd = "show object id %s" % by_id
    elif by_name:
        cmd = "show object name %s" % by_name
    elif by_owner:
        cmd = "show object owner %s" % by_owner
    elif pos_bounds:
        cmd = "show object pos %s %s" % (pos_bounds[0], pos_bounds[1])
    else:
        raise click.UsageError("Give one of --id, --name, --owner, or --pos.")
    _emit(ctx, _run(ctx, cmd))


@object_group.command("part")
@click.option("--id", "by_id", metavar="UUID-OR-LOCAL-ID")
@click.option("--name", "by_name", metavar="NAME")
@click.pass_context
def object_part(ctx, by_id, by_name):
    """Show a prim (part) by id or name."""
    if by_id:
        cmd = "show part id %s" % by_id
    elif by_name:
        cmd = "show part name %s" % by_name
    else:
        raise click.UsageError("Give one of --id or --name.")
    _emit(ctx, _run(ctx, cmd))


@object_group.command("edit-scale")
@click.argument("prim_name")
@click.argument("x", type=float)
@click.argument("y", type=float)
@click.argument("z", type=float)
@click.pass_context
def object_edit_scale(ctx, prim_name, x, y, z):
    """Resize a prim by name (scale)."""
    _emit(ctx, _run(ctx, "edit scale %s %s %s %s" % (prim_name, x, y, z)))


@object_group.command("delete")
@click.argument("local_id")
@click.pass_context
def object_delete(ctx, local_id):
    """Delete an object by UUID or local id."""
    _emit(ctx, _run(ctx, "delete object id %s" % local_id))


@object_group.command("dump")
@click.argument("object_id")
@click.pass_context
def object_dump(ctx, object_id):
    """Dump details of one object by UUID or local id."""
    _emit(ctx, _run(ctx, "dump object id %s" % object_id))


@click.group(name="terrain")
def terrain_group():
    """Terrain inspection and editing."""


@terrain_group.command("show")
@click.pass_context
def terrain_show(ctx):
    _emit(ctx, _run(ctx, "terrain show"))


@terrain_group.command("stats")
@click.pass_context
def terrain_stats(ctx):
    _emit(ctx, _run(ctx, "terrain stats"))


@terrain_group.command("revert")
@click.pass_context
def terrain_revert(ctx):
    _emit(ctx, _run(ctx, "terrain revert"))


@terrain_group.command("fill")
@click.argument("height", type=float)
@click.pass_context
def terrain_fill(ctx, height):
    """Set every terrain height to a single value."""
    _emit(ctx, _run(ctx, "terrain fill %s" % height))


@terrain_group.command("elevate")
@click.argument("amount", type=float)
@click.pass_context
def terrain_elevate(ctx, amount):
    """Raise all terrain by an amount (metres)."""
    _emit(ctx, _run(ctx, "terrain elevate %s" % amount))


@terrain_group.command("lower")
@click.argument("amount", type=float)
@click.pass_context
def terrain_lower(ctx, amount):
    """Lower all terrain by an amount (metres)."""
    _emit(ctx, _run(ctx, "terrain lower %s" % amount))


@terrain_group.command("multiply")
@click.argument("factor", type=float)
@click.pass_context
def terrain_multiply(ctx, factor):
    """Multiply all heights by a factor."""
    _emit(ctx, _run(ctx, "terrain multiply %s" % factor))


@terrain_group.command("load-tile")
@click.argument("filename")
@click.argument("tile_x", type=int)
@click.argument("tile_y", type=int)
@click.option("--size_x", "size_x", type=int, default=None)
@click.option("--size_y", "size_y", type=int, default=None)
@click.pass_context
def terrain_load_tile(ctx, filename, tile_x, tile_y, size_x, size_y):
    """Load a terrain file section into a 256x256 tile."""
    cmd = "terrain load-tile %s %s %s" % (filename, tile_x, tile_y)
    if size_x and size_y:
        cmd += " %s %s" % (size_x, size_y)
    _emit(ctx, _run(ctx, cmd))


@terrain_group.command("save-tile")
@click.argument("filename")
@click.argument("tile_x", type=int)
@click.argument("tile_y", type=int)
@click.option("--size_x", "size_x", type=int, default=None)
@click.option("--size_y", "size_y", type=int, default=None)
@click.pass_context
def terrain_save_tile(ctx, filename, tile_x, tile_y, size_x, size_y):
    """Save a 256x256 terrain tile to a file."""
    cmd = "terrain save-tile %s %s %s" % (filename, tile_x, tile_y)
    if size_x and size_y:
        cmd += " %s %s" % (size_x, size_y)
    _emit(ctx, _run(ctx, cmd))


@click.group(name="user")
def user_group():
    """Grid user administration."""


@user_group.command(name="list")
@click.pass_context
def user_list(ctx):
    """List connected users."""
    _emit(ctx, _run(ctx, "show users"))


@user_group.command("alert")
@click.argument("first")
@click.argument("last")
@click.argument("message")
@click.pass_context
def user_alert(ctx, first, last, message):
    """Send an alert dialog to a user (first and last name)."""
    _emit(ctx, _run(ctx, 'alert user "%s" "%s" "%s"' % (first, last, message)))


@user_group.command("kick")
@click.argument("first")
@click.argument("last")
@click.argument("reason")
@click.pass_context
def user_kick(ctx, first, last, reason):
    """Kick a user (first and last name) with a reason."""
    _emit(ctx, _run(ctx, 'kick user "%s" "%s" "%s"' % (first, last, reason)))


@user_group.command("teleport")
@click.argument("uuid")
@click.argument("x", type=float)
@click.argument("y", type=float)
@click.argument("z", type=float)
@click.pass_context
def user_teleport(ctx, uuid, x, y, z):
    """Teleport a user (avatar UUID) to coordinates."""
    _emit(ctx, _run(ctx, "teleport user %s %s %s %s" % (uuid, x, y, z)))


@click.group(name="script")
def script_group():
    """Script engine control."""


@script_group.command("show")
@click.pass_context
def scripts_show(ctx):
    """List running scripts."""
    _emit(ctx, _run(ctx, "scripts show"))


@script_group.command("start")
@click.pass_context
def scripts_start(ctx):
    """Start the script engine."""
    _emit(ctx, _run(ctx, "scripts start"))


@script_group.command("stop")
@click.pass_context
def scripts_stop(ctx):
    """Stop the script engine."""
    _emit(ctx, _run(ctx, "scripts stop"))


@script_group.command("start-one")
@click.argument("item_name")
@click.pass_context
def script_start_one(ctx, item_name):
    """Start a single script by inventory item name."""
    _emit(ctx, _run(ctx, "script start %s" % item_name))


@script_group.command("stop-one")
@click.argument("item_name")
@click.pass_context
def script_stop_one(ctx, item_name):
    """Stop a single script by inventory item name."""
    _emit(ctx, _run(ctx, "script stop %s" % item_name))


@click.group(name="archive")
def archive_group():
    """Region and inventory archives (OAR / IAR)."""


@archive_group.command("save-oar")
@click.argument("filename")
@click.option("--no-assets", is_flag=True, help="Skip the assets.")
@click.pass_context
def archive_save_oar(ctx, filename, no_assets):
    """Save the current region to an OAR file."""
    flag = "--noassets" if no_assets else ""
    cmd = ("save oar %s %s" % (flag, filename)).replace("  ", " ").strip()
    _emit(ctx, _run(ctx, cmd))


@archive_group.command("load-oar")
@click.argument("filename")
@click.option("--merge", is_flag=True, help="Merge rather than replace.")
@click.option("--skip-assets", is_flag=True, help="Do not restore assets.")
@click.pass_context
def archive_load_oar(ctx, filename, merge, skip_assets):
    """Load an OAR into the current region."""
    flags = " ".join([f for f in [
        "-m" if merge else "",
        "--noassets" if skip_assets else "",
    ] if f])
    cmd = ("load oar %s %s" % (flags, filename)).replace("  ", " ").strip()
    _emit(ctx, _run(ctx, cmd))


@archive_group.command("save-iar")
@click.argument("first")
@click.argument("last")
@click.argument("inventory_path")
@click.option("--password", "pwd", default="")
@click.argument("filename")
@click.pass_context
def archive_save_iar(ctx, first, last, inventory_path, pwd, filename):
    """Save a user's inventory to an IAR file."""
    # Console syntax: save iar <first> <last> <inventory path> <password> [<path>].
    cmd = 'save iar "%s" "%s" "%s" "%s" %s' % (first, last, inventory_path, pwd, filename)
    shown = 'save iar "%s" "%s" "%s" "%s" %s' % (first, last, inventory_path, ("***" if pwd else ""), filename)
    _emit(ctx, _run(ctx, cmd, redacted_command=shown))


@archive_group.command("load-iar")
@click.argument("first")
@click.argument("last")
@click.argument("inventory_path")
@click.option("--password", "pwd", default="")
@click.argument("filename")
@click.option("--merge", is_flag=True, help="Merge into existing inventory.")
@click.pass_context
def archive_load_iar(ctx, first, last, inventory_path, pwd, filename, merge):
    """Load an IAR into a user's inventory."""
    # Console syntax: load iar [-m|--merge] <first> <last> <inventory path> <password> [<path>].
    flag = "-m " if merge else ""
    cmd = 'load iar %s"%s" "%s" "%s" "%s" %s' % (flag, first, last, inventory_path, pwd, filename)
    shown = 'load iar %s"%s" "%s" "%s" "%s" %s' % (flag, first, last, inventory_path, ("***" if pwd else ""), filename)
    _emit(ctx, _run(ctx, cmd, redacted_command=shown))


@click.group(name="config")
def config_group():
    """Runtime simulator configuration."""


@config_group.command("show")
@click.argument("section", required=False)
@click.pass_context
def config_show(ctx, section):
    """Show all config (or one section)."""
    cmd = "config show" + (" %s" % section if section else "")
    _emit(ctx, _run(ctx, cmd))


@config_group.command("get")
@click.argument("section")
@click.argument("key")
@click.pass_context
def config_get(ctx, section, key):
    _emit(ctx, _run(ctx, "config get %s %s" % (section, key)))


@config_group.command("set")
@click.argument("section")
@click.argument("key")
@click.argument("value")
@click.pass_context
def config_set(ctx, section, key, value):
    _emit(ctx, _run(ctx, "config set %s %s %s" % (section, key, value)))


@click.group(name="monitor")
def monitor_group():
    """Server monitoring."""


@monitor_group.command("report")
@click.pass_context
def monitor_report(ctx):
    """Print a monitoring report."""
    _emit(ctx, _run(ctx, "monitor report"))


@click.command(name="exec")
@click.argument("command", required=True)
@click.pass_context
def exec_command(ctx, command):
    """Run a raw OpenSimulator console command string.

    Escape hatch for any console command not modeled as a subcommand.
    Example: cli-anything-opensimulator exec "show version"
    """
    _emit(ctx, _run(ctx, command))
