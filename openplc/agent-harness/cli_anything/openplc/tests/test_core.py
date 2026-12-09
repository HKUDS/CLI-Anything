"""Unit tests for cli-anything-openplc (no OpenPLC Editor/Runtime backend required)."""

from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest
from click.testing import CliRunner

from cli_anything.openplc.core.io_contract import sync_openplc_io_contract, validate_io_contract
from cli_anything.openplc.core.ladder import build_ladder_pou_file, summarize_ladder_pou_file
from cli_anything.openplc.core.project import list_project_pous, read_project_summary, write_st_pou
from cli_anything.openplc.openplc_cli import cli
from cli_anything.openplc.utils.openplc_backend import send_debug_request


def test_validate_io_contract_accepts_qx_qw_and_maps_offsets():
    mapped = validate_io_contract(
        [
            {"name": "Conveyor_Run", "type": "BOOL", "location": "%QX0.0"},
            {"name": "Start_Btn", "type": "BOOL", "location": "%QX4.0"},
            {"name": "Display_Count", "type": "INT", "location": "%QW0"},
        ]
    )
    assert mapped[0]["modbusKind"] == "Coil"
    assert mapped[0]["modbusOffset"] == 0
    assert mapped[1]["modbusOffset"] == 32
    assert mapped[2]["modbusKind"] == "HoldingRegister"
    assert mapped[2]["modbusOffset"] == 0


def test_validate_io_contract_rejects_m_memory_and_unbacked_ix():
    with pytest.raises(ValueError, match="%M memory"):
        validate_io_contract([{"name": "Flag", "type": "BOOL", "location": "%MX0.0"}])

    with pytest.raises(ValueError, match="read-only"):
        validate_io_contract([{"name": "Sensor", "type": "BOOL", "location": "%IX0.0"}])

    allowed = validate_io_contract(
        [{"name": "Sensor", "type": "BOOL", "location": "%IX0.0"}],
        allow_unbacked_inputs=True,
    )
    assert allowed[0]["modbusKind"] == "DiscreteInput"


def test_sync_openplc_io_contract_updates_project_and_modbus_config(tmp_path: Path):
    proj_file = tmp_path / "project.json"
    proj_file.write_text(
        json.dumps({"meta": {"name": "demo"}, "data": {"configuration": {"resource": {"globalVariables": []}}}}),
        encoding="utf-8",
    )

    res = sync_openplc_io_contract(
        tmp_path,
        [
            {"name": "Motor", "type": "BOOL", "location": "%QX0.0"},
            {"name": "Sensor", "type": "BOOL", "location": "%QX4.0"},
            {"name": "Counter_Disp", "type": "INT", "location": "%QW0"},
        ],
    )
    assert res["globalCount"] == 3

    updated = json.loads(proj_file.read_text(encoding="utf-8"))
    assert len(updated["data"]["configuration"]["resource"]["globalVariables"]) == 3

    modbus = json.loads((tmp_path / "devices" / "servers" / "modbus_tcp.json").read_text(encoding="utf-8"))
    assert modbus["modbusSlaveConfig"]["port"] == 502
    assert modbus["modbusSlaveConfig"]["enabled"] is True


def test_ladder_build_and_roundtrip_summary():
    spec = {
        "name": "main",
        "variables": [
            {"name": "Start_Btn", "type": "BOOL", "class": "external"},
            {"name": "Run_Latch", "type": "BOOL", "class": "local"},
            {"name": "T_Delay", "type": "TON", "class": "local"},
            {"name": "Lamp", "type": "BOOL", "class": "external"},
        ],
        "rungs": [
            {
                "comment": "Latch start/stop",
                "flow": [
                    {
                        "kind": "parallel",
                        "branches": [
                            [{"kind": "contact", "var": "Start_Btn"}],
                            [{"kind": "contact", "var": "Run_Latch"}],
                        ],
                    },
                    {"kind": "coil", "var": "Run_Latch"},
                ],
            },
            {
                "comment": "Delayed output",
                "flow": [
                    {"kind": "contact", "var": "Run_Latch"},
                    {"kind": "block", "type": "TON", "instance": "T_Delay", "inputs": {"PT": "T#500ms"}},
                    {"kind": "coil", "var": "Lamp"},
                ],
            },
        ],
    }
    ld_text = build_ladder_pou_file(spec)
    assert ld_text.startswith("PROGRAM main")
    assert "VAR_EXTERNAL" in ld_text
    assert "END_PROGRAM" in ld_text

    summary = summarize_ladder_pou_file(ld_text)
    assert summary["rungCount"] == 2
    assert summary["rungs"][0]["coils"] == ["Run_Latch(default)"]
    assert summary["rungs"][1]["blocks"] == ["TON(T_Delay)"]


def test_st_pou_and_project_summary(tmp_path: Path):
    (tmp_path / "project.json").write_text(
        json.dumps({"meta": {"name": "st_demo"}, "data": {"configuration": {"resource": {"tasks": [], "instances": [], "globalVariables": []}}}}),
        encoding="utf-8",
    )
    write_st_pou(tmp_path, "program", "main", "PROGRAM main\nVAR\nEND_VAR\nEND_PROGRAM")
    pous = list_project_pous(tmp_path)
    assert len(pous) == 1
    assert pous[0]["language"] == "st"

    summary = read_project_summary(tmp_path)
    assert summary["meta"]["name"] == "st_demo"


def test_ndjson_debug_socket_client(tmp_path: Path):
    sock_path = tmp_path / "debug.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(1)

    def serve() -> None:
        conn, _ = srv.accept()
        with conn:
            raw = conn.recv(4096).decode("utf-8").strip()
            req = json.loads(raw)
            resp = {"id": req["id"], "ok": True, "data": {"echo": req["kind"], "names": req.get("names")}}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        res = send_debug_request(sock_path, "read", {"names": ["Config0:Start_Btn"]})
        assert res["echo"] == "read"
        assert res["names"] == ["Config0:Start_Btn"]
    finally:
        srv.close()


def test_cli_json_commands(tmp_path: Path):
    runner = CliRunner()
    proj_dir = tmp_path / "plc"
    proj_dir.mkdir()
    (proj_dir / "project.json").write_text(
        json.dumps({"meta": {"name": "cli_test"}, "data": {"configuration": {"resource": {"globalVariables": []}}}}),
        encoding="utf-8",
    )

    spec_file = tmp_path / "ladder.json"
    spec_file.write_text(
        json.dumps(
            {
                "name": "main",
                "variables": [{"name": "Out1", "type": "BOOL", "class": "local"}],
                "rungs": [{"comment": "r0", "flow": [{"kind": "contact", "var": "Out1"}, {"kind": "coil", "var": "Out1"}]}],
            }
        ),
        encoding="utf-8",
    )

    res = runner.invoke(cli, ["--json", "-p", str(proj_dir), "ladder", "compile-dsl", "--file", str(spec_file)])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["status"] == "ok"
    assert data["summary"]["rungCount"] == 1

    res_sum = runner.invoke(cli, ["--json", "-p", str(proj_dir), "ladder", "summarize", "main"])
    assert res_sum.exit_code == 0, res_sum.output
    assert json.loads(res_sum.output)["rungCount"] == 1

    res_pou_w = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "pou", "write", "helper", "--language", "py", "--code", "def tick():\n    return 1"],
    )
    assert res_pou_w.exit_code == 0, res_pou_w.output
    assert json.loads(res_pou_w.output)["language"] == "py"

    res_pou_r = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "pou", "read", "helper", "--language", "py"],
    )
    assert res_pou_r.exit_code == 0, res_pou_r.output
    assert "return 1" in json.loads(res_pou_r.output)["content"]

    res_target = runner.invoke(
        cli,
        ["--json", "-p", str(proj_dir), "project", "set-target", "--board", "ESP32", "--port", "/dev/ttyUSB0"],
    )
    assert res_target.exit_code == 0, res_target.output
    target_data = json.loads(res_target.output)
    assert target_data["deviceConfiguration"]["deviceBoard"] == "ESP32"
    assert target_data["deviceConfiguration"]["communicationPort"] == "/dev/ttyUSB0"

    res_chk = runner.invoke(cli, ["--json", "engine", "runtime-check", "--port", "59999", "--modbus-port", "59998", "--timeout", "0.2"])
    assert res_chk.exit_code == 0, res_chk.output
    chk = json.loads(res_chk.output)
    assert chk["apiReachable"] is False
    assert chk["modbusReachable"] is False


def test_hardware_mode_allows_ix_iw_and_sets_esp32_board(tmp_path: Path):
    proj_file = tmp_path / "project.json"
    proj_file.write_text(
        json.dumps({"meta": {"name": "esp32_demo"}, "data": {"configuration": {"resource": {"globalVariables": []}}}}),
        encoding="utf-8",
    )

    res = sync_openplc_io_contract(
        tmp_path,
        [
            {"name": "Btn_In", "type": "BOOL", "location": "%IX0.0"},
            {"name": "Adc_In", "type": "INT", "location": "%IW0"},
            {"name": "Led_Out", "type": "BOOL", "location": "%QX0.0"},
        ],
        mode="hardware",
        board="ESP32",
        serial_port="/dev/ttyUSB0",
    )
    assert res["mode"] == "hardware"
    assert res["board"] == "ESP32"
    assert res["modbusServer"] is None
    assert not (tmp_path / "devices" / "servers" / "modbus_tcp.json").exists()

    dev_cfg = json.loads((tmp_path / "devices" / "configuration.json").read_text(encoding="utf-8"))
    assert dev_cfg["deviceBoard"] == "ESP32"
    assert dev_cfg["communicationPort"] == "/dev/ttyUSB0"
