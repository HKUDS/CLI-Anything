"""OpenPLC Runtime v4 I/O addressing & Modbus TCP contract helpers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VALID_LOCATION_RE = re.compile(r"^%(IX|QX|IW|QW)(\d+)(?:\.(\d+))?$", re.IGNORECASE)
FORBIDDEN_MEMORY_RE = re.compile(r"^%M[XBWDL]?\d+", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedLocation:
    prefix: str
    byte_or_word: int
    bit: int | None = None


def parse_and_validate_location(location: str, allow_unbacked_inputs: bool = False) -> ParsedLocation:
    """Validate an IEC address against OpenPLC Runtime v4 Modbus TCP rules."""
    trimmed = location.strip().upper()
    if FORBIDDEN_MEMORY_RE.match(trimmed):
        raise ValueError(
            f'Address "{location}" uses %M memory. Use %QX (%QX0.0-%QX7.7) or %QW (%QW0-%QW31) '
            "for Runtime v4 Modbus exposure."
        )
    match = VALID_LOCATION_RE.match(trimmed)
    if not match:
        raise ValueError(
            f'Invalid IEC address "{location}". Expected %QX<byte>.<bit> or %QW<index> '
            "(or %IX/%IW when hardware producer exists)."
        )

    prefix, raw_index, raw_bit = match.group(1), int(match.group(2)), match.group(3)
    bit = int(raw_bit) if raw_bit is not None else None

    if not allow_unbacked_inputs and prefix in ("IX", "IW"):
        raise ValueError(
            f'Address "{location}" ({prefix}) is read-only to Modbus TCP clients on standalone Runtime v4. '
            "Map Modbus inputs to %QX4.0..%QX7.7 or %QW16..%QW31, or pass --allow-unbacked-inputs."
        )

    if prefix in ("IX", "QX"):
        if bit is None or bit < 0 or bit > 7:
            raise ValueError(f'Bit address "{location}" must specify .0 through .7 (e.g. %{prefix}0.0).')
        linear_bit = raw_index * 8 + bit
        if linear_bit >= 64:
            raise ValueError(
                f'Bit address "{location}" (bit {linear_bit}) exceeds default 64-bit buffer (%{prefix}0.0-%{prefix}7.7).'
            )
    else:
        if bit is not None:
            raise ValueError(f'Word address "{location}" must not include a bit suffix.')
        if raw_index >= 32:
            raise ValueError(f'Word address "{location}" exceeds default 32-register buffer (0..31).')

    return ParsedLocation(prefix=prefix, byte_or_word=raw_index, bit=bit)


def validate_io_contract(
    entries: list[dict[str, Any]],
    *,
    allow_unbacked_inputs: bool = False,
) -> list[dict[str, Any]]:
    """Validate variable names, IEC types, and Modbus locations for uniqueness."""
    seen_names: set[str] = set()
    seen_locations: set[str] = set()
    mapped: list[dict[str, Any]] = []

    for entry in entries:
        name = str(entry.get("name", "")).strip()
        if not re.match(r"^[A-Za-z_]\w*$", name):
            raise ValueError(f'Invalid IEC variable name "{name}".')
        if name.lower() in seen_names:
            raise ValueError(f'Duplicate global variable name "{name}".')
        seen_names.add(name.lower())

        var_type = str(entry.get("type", "")).strip().upper()
        location = str(entry.get("location", "")).strip().upper()
        parsed = parse_and_validate_location(location, allow_unbacked_inputs=allow_unbacked_inputs)

        if location in seen_locations:
            raise ValueError(f'Duplicate IEC address "{location}".')
        seen_locations.add(location)

        if parsed.prefix in ("IX", "QX") and var_type != "BOOL":
            raise ValueError(f'Bit address "{location}" requires type BOOL (got {var_type}).')
        if parsed.prefix in ("IW", "QW") and var_type == "BOOL":
            raise ValueError(f'Word address "{location}" cannot have type BOOL.')

        if parsed.prefix == "QX":
            assert parsed.bit is not None
            modbus_kind = "Coil"
            modbus_offset = parsed.byte_or_word * 8 + parsed.bit
        elif parsed.prefix == "IX":
            assert parsed.bit is not None
            modbus_kind = "DiscreteInput"
            modbus_offset = parsed.byte_or_word * 8 + parsed.bit
        elif parsed.prefix == "QW":
            modbus_kind = "HoldingRegister"
            modbus_offset = parsed.byte_or_word
        else:
            modbus_kind = "InputRegister"
            modbus_offset = parsed.byte_or_word

        mapped.append(
            {
                "name": name,
                "type": var_type,
                "location": location,
                "initialValue": entry.get("initialValue"),
                "documentation": entry.get("documentation"),
                "modbusKind": modbus_kind,
                "modbusOffset": modbus_offset,
            }
        )

    return mapped


def set_device_target(
    project_dir: str | Path,
    *,
    board: str,
    serial_port: str | None = None,
    runtime_ip: str | None = None,
) -> dict[str, Any]:
    """Update `devices/configuration.json` target board, serial port, or Runtime IP."""
    root = Path(project_dir)
    if not (root / "project.json").is_file():
        raise RuntimeError(f"project.json not found at {root}")

    devices_dir = root / "devices"
    devices_dir.mkdir(parents=True, exist_ok=True)
    dev_cfg_path = devices_dir / "configuration.json"
    dev_cfg = json.loads(dev_cfg_path.read_text(encoding="utf-8")) if dev_cfg_path.is_file() else {}
    dev_cfg["deviceBoard"] = board
    if serial_port is not None:
        dev_cfg["communicationPort"] = serial_port
    else:
        dev_cfg.setdefault("communicationPort", "")
    if runtime_ip is not None:
        dev_cfg["runtimeIpAddress"] = runtime_ip
    else:
        dev_cfg.setdefault("runtimeIpAddress", "127.0.0.1")
    dev_cfg_path.write_text(json.dumps(dev_cfg, indent=2) + "\n", encoding="utf-8")

    return {
        "status": "ok",
        "projectDir": str(root),
        "deviceConfigurationPath": str(dev_cfg_path),
        "deviceConfiguration": dev_cfg,
    }


def sync_openplc_io_contract(
    project_dir: str | Path,
    entries: list[dict[str, Any]],
    *,
    mode: str = "modbus",
    board: str = "OpenPLC Runtime v4",
    serial_port: str | None = None,
    runtime_ip: str = "127.0.0.1",
    allow_unbacked_inputs: bool = False,
    enable_modbus: bool | None = None,
    modbus_host: str = "0.0.0.0",
    modbus_port: int = 502,
    slave_id: int = 1,
    qx_bits: int = 64,
    qw_count: int = 32,
) -> dict[str, Any]:
    """Validate and write `project.json` globals plus target device / Modbus TCP config."""
    if mode not in ("modbus", "hardware"):
        raise ValueError(f'Invalid mode "{mode}". Expected "modbus" or "hardware".')

    root = Path(project_dir)
    project_json_path = root / "project.json"
    if not project_json_path.is_file():
        raise RuntimeError(f"project.json not found at {root}")

    allow_inputs = allow_unbacked_inputs or (mode == "hardware")
    mapped = validate_io_contract(entries, allow_unbacked_inputs=allow_inputs)

    project_data = json.loads(project_json_path.read_text(encoding="utf-8"))
    data = project_data.setdefault("data", {})
    config = data.setdefault("configuration", {})
    resource = config.setdefault("resource", {})

    globals_list = []
    for item in mapped:
        var_obj: dict[str, Any] = {
            "name": item["name"],
            "class": "global",
            "type": {"definition": "base-type", "value": item["type"].lower()},
            "location": item["location"],
            "documentation": item["documentation"] or "",
        }
        if item.get("initialValue") is not None:
            var_obj["initialValue"] = {"simpleValue": {"value": str(item["initialValue"])}}
        globals_list.append(var_obj)

    resource["globalVariables"] = globals_list
    project_json_path.write_text(json.dumps(project_data, indent=2) + "\n", encoding="utf-8")

    set_device_target(root, board=board, serial_port=serial_port, runtime_ip=runtime_ip)

    write_modbus = (mode == "modbus") if enable_modbus is None else enable_modbus
    modbus_path_str: str | None = None
    if write_modbus:
        servers_dir = root / "devices" / "servers"
        servers_dir.mkdir(parents=True, exist_ok=True)
        modbus_cfg = {
            "name": "modbus_tcp",
            "protocol": "modbus-tcp",
            "modbusSlaveConfig": {
                "enabled": True,
                "transports": ["tcp"],
                "networkInterface": modbus_host,
                "port": modbus_port,
                "slaveId": slave_id,
                "bufferMapping": {
                    "coils": {"qxBits": qx_bits},
                    "holdingRegisters": {"qwCount": qw_count},
                },
            },
        }
        modbus_path = servers_dir / "modbus_tcp.json"
        modbus_path.write_text(json.dumps(modbus_cfg, indent=2) + "\n", encoding="utf-8")
        modbus_path_str = str(modbus_path)

    return {
        "status": "ok",
        "mode": mode,
        "board": board,
        "projectDir": str(root),
        "globalCount": len(mapped),
        "modbusServer": modbus_path_str,
        "mappings": mapped,
    }
