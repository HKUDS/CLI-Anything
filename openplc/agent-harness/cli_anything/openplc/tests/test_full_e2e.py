"""End-to-end tests requiring a real `openplc-cli` / OpenPLC Editor v4 installation."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

import pytest
from click.testing import CliRunner

from cli_anything.openplc.openplc_cli import cli
from cli_anything.openplc.utils.openplc_backend import is_available

pytestmark = pytest.mark.skipif(not is_available(), reason="openplc-cli / OpenPLC Editor v4 not installed")


def _runtime_v4_ready() -> bool:
    if not (os.environ.get("OPENPLC_USER") and os.environ.get("OPENPLC_PASSWORD")):
        return False
    host = os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1")
    try:
        with socket.create_connection((host, 8443), timeout=1.0):
            return True
    except OSError:
        return False


def test_e2e_create_io_ladder_compile(tmp_path: Path):
    runner = CliRunner()
    proj_dir = tmp_path / "e2e_plc"

    res_create = runner.invoke(
        cli,
        ["--json", "project", "create", "e2e_plc", "--path", str(tmp_path), "--language", "ld"],
    )
    assert res_create.exit_code == 0, res_create.output
    created_data = json.loads(res_create.output)
    assert Path(created_data["projectPath"]) == proj_dir

    io_spec = json.dumps(
        [
            {"name": "Motor_Out", "type": "BOOL", "location": "%QX0.0"},
            {"name": "Start_In", "type": "BOOL", "location": "%QX4.0"},
        ]
    )
    res_io = runner.invoke(cli, ["--json", "-p", str(proj_dir), "io", "sync", "--spec", io_spec])
    assert res_io.exit_code == 0, res_io.output

    ladder_spec = json.dumps(
        {
            "name": "main",
            "variables": [
                {"name": "Start_In", "type": "BOOL", "class": "external"},
                {"name": "Motor_Out", "type": "BOOL", "class": "external"},
            ],
            "rungs": [
                {
                    "comment": "Drive motor from start input",
                    "flow": [
                        {"kind": "contact", "var": "Start_In"},
                        {"kind": "coil", "var": "Motor_Out"},
                    ],
                }
            ],
        }
    )
    res_compile = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "ladder", "compile-dsl", "--spec", ladder_spec, "--validate"],
    )
    assert res_compile.exit_code == 0, res_compile.output
    payload = json.loads(res_compile.output)
    assert payload["status"] == "ok"
    assert payload["summary"]["rungCount"] == 1

    res_inspect = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "project", "inspect-image", "--target", "OpenPLC Runtime v4"],
    )
    assert res_inspect.exit_code == 0, res_inspect.output
    assert json.loads(res_inspect.output)["ok"] is True

    res_pkgs = runner.invoke(cli, ["--json", "build", "packages"])
    assert res_pkgs.exit_code == 0, res_pkgs.output
    boards = [b["name"] for b in json.loads(res_pkgs.output)["boards"]]
    assert "OpenPLC Runtime v4" in boards

    res_sim = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "build", "simulate", "--duration-ms", "2500"],
    )
    assert res_sim.exit_code == 0, res_sim.output
    assert json.loads(res_sim.output)["status"] == "ok"


@pytest.mark.skipif(not _runtime_v4_ready(), reason="OpenPLC Runtime v4 (:8443) or OPENPLC_USER/PASSWORD not configured")
def test_e2e_runtime_v4_upload_and_live_debug(tmp_path: Path):
    runner = CliRunner()
    proj_dir = tmp_path / "rt_e2e"

    res_create = runner.invoke(
        cli,
        ["--json", "project", "create", "rt_e2e", "--path", str(tmp_path), "--language", "ld"],
    )
    assert res_create.exit_code == 0, res_create.output

    io_spec = json.dumps(
        [
            {"name": "Motor_Out", "type": "BOOL", "location": "%QX0.0"},
            {"name": "Start_In", "type": "BOOL", "location": "%QX4.0"},
        ]
    )
    res_io = runner.invoke(cli, ["--json", "-p", str(proj_dir), "io", "sync", "--spec", io_spec])
    assert res_io.exit_code == 0, res_io.output

    ladder_spec = json.dumps(
        {
            "name": "main",
            "variables": [
                {"name": "Start_In", "type": "BOOL", "class": "external"},
                {"name": "Motor_Out", "type": "BOOL", "class": "external"},
            ],
            "rungs": [
                {
                    "comment": "Live debug test rung",
                    "flow": [
                        {"kind": "contact", "var": "Start_In"},
                        {"kind": "coil", "var": "Motor_Out"},
                    ],
                }
            ],
        }
    )
    res_lad = runner.invoke(cli, ["--json", "-p", str(proj_dir), "ladder", "compile-dsl", "--spec", ladder_spec])
    assert res_lad.exit_code == 0, res_lad.output

    host = os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1")
    res_up = runner.invoke(cli, ["--json", "-p", str(proj_dir), "build", "upload", "--host", host, "--yes"])
    assert res_up.exit_code == 0, res_up.output

    res_open = runner.invoke(cli, ["--json", "-p", str(proj_dir), "debug", "open", "--host", host])
    assert res_open.exit_code == 0, res_open.output
    session_id = json.loads(res_open.output)["sessionId"]

    try:
        for cmd_args in (
            ["debug", "status", "--session", session_id],
            ["debug", "vars", "--session", session_id],
            ["debug", "force", "--session", session_id, "Config0:Start_In", "true"],
            ["debug", "read", "--session", session_id, "Config0:Start_In", "Config0:Motor_Out"],
            ["debug", "watch", "--session", session_id, "Config0:Start_In"],
            ["debug", "poll", "--session", session_id],
            ["debug", "unwatch", "--session", session_id, "Config0:Start_In"],
            ["debug", "unforce", "--session", session_id, "Config0:Start_In"],
        ):
            r = runner.invoke(cli, ["--json", *cmd_args])
            assert r.exit_code == 0, r.output
    finally:
        runner.invoke(cli, ["--json", "debug", "close", "--session", session_id])
