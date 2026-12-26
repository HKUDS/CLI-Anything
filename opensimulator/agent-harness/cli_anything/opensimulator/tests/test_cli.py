"""CLI wiring tests: catch import-time and registration errors.

These never touch the server; they only prove the Click app assembles and the
command groups are wired. Importing the module exercises every decorator.
"""

from click.testing import CliRunner

from cli_anything.opensimulator.opensimulator_cli import cli


def test_cli_registers_all_command_groups():
    names = set(cli.commands.keys())
    for expected in (
        "server",
        "region",
        "object",
        "terrain",
        "user",
        "script",
        "archive",
        "config",
        "monitor",
        "exec",
    ):
        assert expected in names, "missing command group: %s" % expected


def test_cli_help_exits_zero():
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert "server" in result.output
    assert "region" in result.output
    assert "exec" in result.output


def test_server_subgroup_help_exits_zero():
    runner = CliRunner()
    result = runner.invoke(cli, ["server", "--help"])
    assert result.exit_code == 0, result.output
    assert "version" in result.output
    assert "uptime" in result.output
