"""End-to-end tests against the live local OpenSimulator server.

These tests require the real server (started with ``-console=rest``) and the
console credentials exported as OPENSIM_CONSOLE_USER / OPENSIM_CONSOLE_PASS.
They fail loudly (not skip) when the server or credentials are missing: there
is nothing meaningful to assert without the real backend.

Run from the harness root:

    export OPENSIM_CONSOLE_URL=http://127.0.0.1:9000
    export OPENSIM_CONSOLE_USER=... OPENSIM_CONSOLE_PASS=...
    pytest -v
"""

import json
import os

import pytest

from click.testing import CliRunner

from cli_anything.opensimulator.opensimulator_cli import cli
from cli_anything.opensimulator.utils import ConsoleError, OpenSimConsole


def _console():
    user = os.environ.get("OPENSIM_CONSOLE_USER")
    password = os.environ.get("OPENSIM_CONSOLE_PASS")
    if not user or not password:
        pytest.fail(
            "OPENSIM_CONSOLE_USER / OPENSIM_CONSOLE_PASS are required. "
            "Export them, then rerun."
        )
    return OpenSimConsole()


def _run(command):
    try:
        return _console().run(command)
    except ConsoleError as exc:
        pytest.fail("Console error for '%s': %s" % (command, exc))


def test_show_version():
    result = _run("show version")
    assert result.text, "expected non-empty version output"
    assert "OpenSim" in result.text


def test_show_regions():
    result = _run("show regions")
    # A functioning standalone has at least one region; our local install has
    # "Ariadne Test Region".
    assert result.text.strip(), "expected at least one region in 'show regions'"


def test_show_uptime():
    result = _run("show uptime")
    # Real output: "Time now is ... / Server has been running since ... /
    # That is an elapsed time of ..." — assert on the actual phrasing.
    lower = result.text.lower()
    assert "elapsed time" in lower


def test_show_users():
    result = _run("show users")
    assert result.text.strip(), "expected 'show users' to produce output"


def test_show_object_pos():
    result = _run("show object pos <0,0,0> <256,256,256>")
    assert "object(s) found" in result.text


def test_cli_server_version():
    """Exercise the full CLI stack (not just the backend) against the server."""
    runner = CliRunner()
    result = runner.invoke(cli, ["server", "version"])
    assert result.exit_code == 0, result.output
    assert "OpenSim" in result.output


def test_cli_json_region_list():
    """Prove --json produces machine-readable output from real responses."""
    runner = CliRunner()
    result = runner.invoke(cli, ["--json", "region", "list"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["command"] == "show regions"
    assert isinstance(data["lines"], list) and data["lines"], "expected lines"


def test_cli_object_show_pos():
    """Exercise the corrected angle-bracket object position query via the CLI."""
    runner = CliRunner()
    result = runner.invoke(
        cli, ["object", "show", "--pos", "<0,0,0>", "<256,256,256>"]
    )
    assert result.exit_code == 0, result.output
    assert "object(s) found" in result.output
