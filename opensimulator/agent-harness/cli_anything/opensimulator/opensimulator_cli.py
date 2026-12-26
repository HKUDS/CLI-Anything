"""Top-level CLI: ``cli-anything-opensimulator``.

Runs a single command (``--json`` for machine output) or, when invoked with no
subcommand, drops into a stateful REPL. The REPL keeps a single console session
and lets you type console commands directly, e.g. ``show regions``.
"""

import cmd

import click

from cli_anything.opensimulator import __version__
from cli_anything.opensimulator.core.commands import (
    archive_group,
    config_group,
    exec_command,
    monitor_group,
    object_group,
    region_group,
    script_group,
    server_group,
    terrain_group,
    user_group,
)
from cli_anything.opensimulator.core.output import emit_result
from cli_anything.opensimulator.utils import DEFAULT_URL, ConsoleError, OpenSimConsole
from cli_anything.opensimulator.utils.repl_skin import ReplSkin


class OpenSimRepl(cmd.Cmd):
    """Stateful console REPL: type OpenSimulator console commands directly."""

    prompt = "opensim> "

    def __init__(self, console, json_mode=False):
        super().__init__()
        self.console = console
        self.json_mode = json_mode
        self.skin = ReplSkin("opensimulator", version=__version__)
        self.prompt = self.skin.prompt()

    def emptyline(self):
        """Ignore blank lines (do not repeat the last command)."""
        return

    def default(self, line):
        if not line.strip():
            return
        try:
            result = self.console.run(line)
        except ConsoleError as exc:
            print("error: %s" % exc)
            return
        emit_result(result, self.json_mode)

    def _leave(self):
        self.skin.print_goodbye()
        return True

    def do_exit(self, _arg):
        """Leave the REPL."""
        return self._leave()

    def do_quit(self, arg):
        """Leave the REPL."""
        return self.do_exit(arg)

    def do_EOF(self, _arg):
        print()
        return self._leave()


def _repl(ctx):
    cfg = ctx.ensure_object(dict)
    console = OpenSimConsole(
        url=cfg.get("url"), user=cfg.get("user"), password=cfg.get("password")
    )
    try:
        console._start_session()  # noqa: fail fast with a clear message
    except ConsoleError as exc:
        raise click.ClickException(str(exc))
    repl = OpenSimRepl(console, cfg.get("json", False))
    repl.skin.print_banner()
    repl.cmdloop()


CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])


@click.group(
    name="cli-anything-opensimulator",
    invoke_without_command=True,
    context_settings=CONTEXT_SETTINGS,
)
@click.option(
    "--url",
    envvar="OPENSIM_CONSOLE_URL",
    default=DEFAULT_URL,
    show_default=True,
    help="REST console base URL.",
)
@click.option(
    "--user",
    envvar="OPENSIM_CONSOLE_USER",
    default=None,
    help="Console user. Defaults to $OPENSIM_CONSOLE_USER.",
)
@click.option(
    "--password",
    envvar="OPENSIM_CONSOLE_PASS",
    default=None,
    hide_input=False,
    help="Console password. Defaults to $OPENSIM_CONSOLE_PASS.",
)
@click.option(
    "--json",
    "json_mode",
    is_flag=True,
    help="Emit structured JSON instead of console text.",
)
@click.version_option(version=__version__, prog_name="cli-anything-opensimulator")
@click.pass_context
def cli(ctx, url, user, password, json_mode):
    """Stateful OpenSimulator console harness.

    Run a single command, e.g.:

        cli-anything-opensimulator server version
        cli-anything-opensimulator --json region list
        cli-anything-opensimulator exec "show users"

    Or run with no subcommand to enter the interactive console REPL.
    """
    ctx.ensure_object(dict)
    cfg = ctx.obj
    cfg["url"] = url
    cfg["user"] = user
    cfg["password"] = password
    cfg["json"] = json_mode
    if ctx.invoked_subcommand is None:
        _repl(ctx)


# Attach command groups and the raw exec escape hatch.
cli.add_command(server_group)
cli.add_command(region_group)
cli.add_command(object_group)
cli.add_command(terrain_group)
cli.add_command(user_group)
cli.add_command(script_group)
cli.add_command(archive_group)
cli.add_command(config_group)
cli.add_command(monitor_group)
cli.add_command(exec_command)


def cli_main():
    """Console-script entry point (wraps sys.argv for testability)."""
    cli()


if __name__ == "__main__":
    cli_main()
