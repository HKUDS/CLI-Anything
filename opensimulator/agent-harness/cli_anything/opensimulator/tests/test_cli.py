"""CLI wiring tests: catch import-time and registration errors.

These never touch the server; they only prove the Click app assembles, the
command groups are wired, and command strings are built correctly (including
credential redaction and OAR/IAR flag mapping). Importing the module exercises
every decorator.
"""

import json

from click.testing import CliRunner

from cli_anything.opensimulator.core import commands as cmd_mod
from cli_anything.opensimulator.opensimulator_cli import cli
from cli_anything.opensimulator.utils.opensim_backend import ConsoleResult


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


def _fake_run_capturing(monkeypatch):
    """Replace commands._run with a recorder that returns a ConsoleResult."""
    captured = {}

    def fake_run(ctx, command, redacted_command=None):
        captured["command"] = command
        captured["redacted_command"] = redacted_command
        return ConsoleResult(command, [], redacted_command=redacted_command)

    monkeypatch.setattr(cmd_mod, "_run", fake_run)
    return captured


def test_server_ping_json_emits_structured_output(monkeypatch):
    monkeypatch.setattr(cmd_mod.OpenSimConsole, "_start_session", lambda self: "SID")
    runner = CliRunner()
    result = runner.invoke(cli, ["--json", "server", "ping"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["ok"] is True
    assert data["url"] == "http://127.0.0.1:9000"


def test_server_ping_text_bounces_ok(monkeypatch):
    monkeypatch.setattr(cmd_mod.OpenSimConsole, "_start_session", lambda self: "SID")
    runner = CliRunner()
    result = runner.invoke(cli, ["server", "ping"])
    assert result.exit_code == 0, result.output
    assert "ok: connected to" in result.output


def test_archive_save_iar_builds_correct_command_and_redacts(monkeypatch):
    captured = _fake_run_capturing(monkeypatch)
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["archive", "save-iar", "Alice", "Chung", "/", "--password", "hunter2", "a.iar"],
    )
    assert result.exit_code == 0, result.output
    assert captured["command"] == 'save iar "Alice" "Chung" "/" "hunter2" a.iar'
    assert captured["redacted_command"] == 'save iar "Alice" "Chung" "/" "***" a.iar'


def test_archive_load_iar_builds_correct_command_and_redacts(monkeypatch):
    captured = _fake_run_capturing(monkeypatch)
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["archive", "load-iar", "Alice", "Chung", "/", "--merge", "--password", "pw", "b.iar"],
    )
    assert result.exit_code == 0, result.output
    assert captured["command"] == 'load iar -m "Alice" "Chung" "/" "pw" b.iar'
    assert captured["redacted_command"] == 'load iar -m "Alice" "Chung" "/" "***" b.iar'


def test_archive_save_iar_json_redacts_password(monkeypatch):
    def fake_run(ctx, command, redacted_command=None):
        return ConsoleResult(command, [(1, "ok")], redacted_command=redacted_command)

    monkeypatch.setattr(cmd_mod, "_run", fake_run)
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--json", "archive", "save-iar", "Alice", "Chung", "/", "--password", "hunter2", "a.iar"],
    )
    assert result.exit_code == 0, result.output
    assert "hunter2" not in result.output
    data = json.loads(result.output)
    assert data["command"] == 'save iar "Alice" "Chung" "/" "***" a.iar'


def test_archive_oar_options_map_to_console_flags(monkeypatch):
    captured = _fake_run_capturing(monkeypatch)
    runner = CliRunner()

    result = runner.invoke(cli, ["archive", "save-oar", "--no-assets", "r.oar"])
    assert result.exit_code == 0, result.output
    assert captured["command"] == "save oar --noassets r.oar"

    result = runner.invoke(cli, ["archive", "load-oar", "--merge", "--skip-assets", "r.oar"])
    assert result.exit_code == 0, result.output
    assert captured["command"] == "load oar -m --noassets r.oar"
