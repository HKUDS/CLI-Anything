---
name: "cli-anything-tplink"
description: >-
  Local control of TP-Link Archer routers (AX20 and similar): status, connected clients, Wi-Fi on/off, DHCP reservations, access control, reboot
---

# cli-anything-tplink

CLI harness for TP-Link Archer routers over the LAN web API (via `tplinkrouterc6u`).

## Installation

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=tplink/agent-harness
```

## Authentication

Set `TPLINK_PASSWORD` (router admin password) and optionally `TPLINK_HOST`
(default `192.168.0.1`). Or `cli-anything-tplink config set password` (prompts).
Run `cli-anything-tplink detect --login --save` once to pin the router's client type (one login per candidate, at most 3). For an Archer AX20 the client is `TplinkRouter`.
Never echo or log the password.

## Commands

Always pass `--json` first for agent use, e.g. `cli-anything-tplink --json status`.

### Read
- `detect [--login] [--save]` — identify router type (no credentials unless `--login`)
- `auth test` — verify login
- `info` — model / firmware
- `status [--devices]` — WAN/LAN IP, CPU, memory, client counts, Wi-Fi state
- `wan` — IPv4 WAN details
- `clients list [--kind all|wifi|wired|guest|iot]` — connected devices
- `devices [--offline] [--sort ip|name|traffic|online] [--no-vendors]` — merged inventory (clients + leases + reservations + manufacturer); prefer this for "what's on my network"
- `devices update-vendors` — one-time download of the public vendor list (sends no MACs)
- `wifi list` — on/off for each network
- `wifi get --band 2g|5g [--network host|guest] [--show-password]`
- `dhcp leases`, `dhcp reservations list`
- `port-forwards`
- `access blocked`

### Change (confirm with the user first)
- `wifi on|off --band 2g [--band 5g] [--network host|guest]`
- `dhcp reservations add <MAC> <IP> [--comment C]`
- `dhcp reservations update <MAC> [--ip IP] [--comment C] [--enable|--disable]`
- `dhcp reservations delete <MAC> --yes`
- `port-forwards update <NAME> [--ip IP] [--enable|--disable]`
- `access block <MAC> [--name N]`, `access unblock <MAC>`
- `reboot --yes` — drops every connection for 1-2 minutes

### Config
- `config set <host|username|password|client|timeout|verify_ssl> [value]`
- `config unset <key>`, `config show`

## Notes for agents
- One admin session at a time: each command logs in and out, and signs out any open web UI session.
- Turning off the Wi-Fi band you are connected over will cut your own connection.
- Errors come back as `{"error": ..., "type": ...}` with exit code 1.
