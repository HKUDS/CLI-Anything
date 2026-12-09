# OpenPLC Editor v4 & Runtime v4 — CLI Harness SOP

## Overview
`cli-anything-openplc` wraps **OpenPLC Editor v4 (`openplc-cli` / AppImage `--cli`)** and **OpenPLC Runtime v4** into an agent-native Click CLI with `--json` output, interactive REPL (`utils/repl_skin.py`), declarative **Ladder DSL → `.ld`** generation, **Modbus TCP (`%QX`/`%QW`) I/O contract** validation, and **NDJSON Unix socket debugging**.

## Architecture
- `cli_anything/openplc/openplc_cli.py`: Click entrypoint, `--json`, `-p/--project`, command groups (`project`, `st`, `ladder`, `io`, `build`, `debug`, `engine`, `session`).
- `cli_anything/openplc/core/project.py`: Project metadata inspection (`project.json`, `devices/configuration.json`, `devices/servers/*.json`) and Structured Text (`.st`) read/write.
- `cli_anything/openplc/core/io_contract.py`: Runtime v4 Modbus TCP addressing validator (`%QX0.0..%QX7.7`, `%QW0..%QW31`, rejecting `%M` and unbacked `%IX`/`%IW` unless explicitly allowed) and `modbus_tcp.json` (`0.0.0.0:502`) generator.
- `cli_anything/openplc/core/ladder.py`: Compiles compact declarative rung DSL (`contact`, `coil`, `parallel`, `block` — `TON`, `TOF`, `TP`, `CTU`, `CTD`, `CTUD`, `R_TRIG`, `F_TRIG`, `SR`, `RS`, `MOVE`, math, comparators) into OpenPLC Editor v4 `.ld` node/edge graphs and summarizes `.ld` files back to compact rung lists.
- `cli_anything/openplc/utils/openplc_backend.py`: Discovers `openplc-cli` or `OpenPLC.Editor-*.AppImage`, invokes `--cli --json` without shell interpolation, passes `OPENPLC_USER`/`OPENPLC_PASSWORD` via child env, and talks NDJSON over `<userData>/User/cli-sessions/<session>.sock`.

## Target Modes (Runtime v4 Modbus vs Hardware / ESP32 / Serial)
- **Runtime v4 Modbus mode (`--mode modbus`, default)**:
  - Sets `devices/configuration.json` `deviceBoard = "OpenPLC Runtime v4"` and writes `devices/servers/modbus_tcp.json` (`modbusSlaveConfig`, `0.0.0.0:502`).
  - **Outputs (PLC → client)**: `%QX0.0..%QX3.7` (Coils `0..31`), `%QW0..%QW15` (Holding Registers `0..15`).
  - **Inputs (client → PLC)**: `%QX4.0..%QX7.7` (Coils `32..63`), `%QW16..%QW31` (Holding Registers `16..31`).
- **Hardware / Microcontroller mode (`--mode hardware --board <board> --port <serial>`)**:
  - Supports ESP32, Arduino, and VPP board packages (`build packages-install <file.vpp>` + `build devices`).
  - Allows physical GPIO inputs (`%IX`, `%IW`) alongside `%QX`/`%QW` without forcing `modbus_tcp.json`.
  - Use `project set-target`, `build compile --target <board> --port <serial>`, `build upload --port <serial> --target <board>`, and `debug open --port <serial> --target <board>`.
- **Debug names**: Globals map to `Config0:<VarName>`, POU locals map to `<PouName>:<VarName>`.
