---
name: "cli-anything-openplc"
description: >-
  Agent-native CLI for OpenPLC Editor v4 & Runtime v4 — PLC projects, Ladder DSL compilation, Modbus %QX/%QW contracts, headless build/upload, and live NDJSON debug.
---

# OpenPLC Editor v4 CLI

Agent-native CLI for **OpenPLC Editor v4** (`openplc-cli`) and **OpenPLC Runtime v4**. Create IEC 61131-3 projects, compile declarative Ladder DSL specs to `.ld`, edit Structured Text `.st` POUs, validate `%QX`/`%QW` Modbus TCP contracts, compile/upload/simulate headless, and debug live variables over NDJSON Unix sockets.

## Installation

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=openplc/agent-harness
```

## Requirements

- Python 3.10+
- OpenPLC Editor v4.4.0+ (`openplc-cli` on `PATH`, or set `OPENPLC_CLI_BIN` / `OPENPLC_APPIMAGE_PATH`)
- Optional: OpenPLC Runtime v4 (`:8443` / `:502`) with `OPENPLC_USER` and `OPENPLC_PASSWORD` env vars for `build upload` and `debug open`

## Commands

### Engine & Project Management

```bash
# Check openplc-cli availability and Runtime v4 port reachability (:8443 / :502)
cli-anything-openplc --json engine status
cli-anything-openplc --json engine runtime-check --host 127.0.0.1

# Create a new OpenPLC v4 Ladder project or library
cli-anything-openplc --json project create my_plc --path . --language ld --type plc-project

# Configure target board (Runtime v4 or ESP32/Arduino serial board)
cli-anything-openplc --json -p ./my_plc project set-target --board "ESP32" --port /dev/ttyUSB0

# Inspect project metadata, tasks, globals, servers, and POUs
cli-anything-openplc --json -p ./my_plc project info
cli-anything-openplc --json -p ./my_plc project pous
cli-anything-openplc --json -p ./my_plc project inspect-image --target "OpenPLC Runtime v4" --verbose
```

### I/O Contract (Runtime v4 Modbus TCP vs Hardware GPIO)

```bash
# Validate %QX/%QW mapping JSON before writing
cli-anything-openplc --json io validate --file io_map.json

# Runtime v4 Modbus TCP mode (writes globals + devices/servers/modbus_tcp.json)
cli-anything-openplc --json -p ./my_plc io sync --file io_map.json --mode modbus --qx-bits 64 --qw-count 32

# Hardware mode (ESP32/Arduino/VPP: allows %IX/%IW physical pins, skips modbus_tcp.json)
cli-anything-openplc --json -p ./esp_plc io sync --file gpio_map.json --mode hardware --board "ESP32" --port /dev/ttyUSB0
```

### Ladder DSL, Structured Text & Multi-Language POUs

```bash
# Compile declarative Ladder DSL JSON into a valid OpenPLC v4 .ld POU (and optionally compile-check)
cli-anything-openplc --json -p ./my_plc ladder compile-dsl --file main_ladder.json --validate

# Summarize rungs in an existing .ld POU without dumping raw node coordinates
cli-anything-openplc --json -p ./my_plc ladder summarize main

# Read/write Structured Text (.st) or any language (st, il, ld, fbd, sfc, py, cpp)
cli-anything-openplc --json -p ./my_plc st read main
cli-anything-openplc --json -p ./my_plc st write main --file main.st --validate
cli-anything-openplc --json -p ./my_plc pou write helper --language py --file helper.py
```

### Build, Packages, Simulate & Upload

```bash
cli-anything-openplc --json build packages
cli-anything-openplc --json build packages-install ./my_board.vpp
cli-anything-openplc --json build devices --timeout 2000
cli-anything-openplc --json -p ./my_plc build compile --target "OpenPLC Runtime v4"
cli-anything-openplc --json -p ./my_plc build simulate --duration-ms 3000
cli-anything-openplc --json -p ./my_plc build upload --host 127.0.0.1 --yes
```

### Live Debug (NDJSON Unix Socket)

```bash
cli-anything-openplc --json -p ./my_plc debug open --host 127.0.0.1 --upload-if-needed
cli-anything-openplc --json debug status --session <id>
cli-anything-openplc --json debug vars --session <id>
cli-anything-openplc --json debug read --session <id> Config0:Start_Btn main:Run_Latch
cli-anything-openplc --json debug watch --session <id> Config0:Start_Btn
cli-anything-openplc --json debug poll --session <id>
cli-anything-openplc --json debug force --session <id> Config0:Start_Btn true
cli-anything-openplc --json debug close --session <id>
```

## JSON Mode

Pass `--json` before any subcommand for structured JSON output suitable for AI agent parsing.
