# cli-anything-openplc

Agent-native CLI harness for **OpenPLC Editor v4 (`openplc-cli`)** and **OpenPLC Runtime v4**.

## Features
- Create and inspect IEC 61131-3 PLC projects (`project.json`, POUs, I/O image sizes)
- Compile declarative **Ladder DSL** specs into valid OpenPLC v4 `.ld` files and summarize existing `.ld` rungs
- Read/write **Structured Text (`.st`)** POUs
- Validate & sync **Runtime v4 Modbus TCP (`0.0.0.0:502`)** I/O contracts (`%QX`/`%QW`, rejecting `%M` and unbacked `%IX`/`%IW` unless explicitly allowed)
- Headless compile, upload (`:8443`), bounded simulation, device/package discovery, and live **NDJSON Unix socket debugging**
- Structured `--json` output on all commands plus interactive REPL (`session`)

## Requirements
- Python 3.10+
- OpenPLC Editor v4.4.0+ (`openplc-cli` on `PATH` or `OPENPLC_APPIMAGE_PATH`)
- Optional: OpenPLC Runtime v4 (`:8443` / `:502`) for remote upload & live debug
