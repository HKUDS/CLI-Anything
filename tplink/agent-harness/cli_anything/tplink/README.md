# cli-anything-tplink

Control a TP-Link Archer router (tested target: **Archer AX20**) from the
command line, over your LAN. Verified on Archer AX20 v1.20 (firmware
1.3.6 Build 20230830) with the `TplinkRouter` client. Built on
[`tplinkrouterc6u`](https://github.com/AlexandrErohin/TP-Link-Archer-C6U),
which implements the router's encrypted web-UI protocol.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=tplink/agent-harness
# or, from a checkout:
pip install -e tplink/agent-harness
```

Python 3.10+.

## Setup

```bash
export TPLINK_PASSWORD='your-router-admin-password'   # recommended
cli-anything-tplink config set host 192.168.0.1       # if not the default
cli-anything-tplink detect                            # identify router type, no password sent
cli-anything-tplink detect --login --save             # if ambiguous: one login per candidate (max 3)
cli-anything-tplink auth test
```

Instead of the environment variable, `cli-anything-tplink config set password`
prompts and stores it in `~/.config/cli-anything-tplink/config.json` (mode 0600).

On the AX20 the library's own detection is ambiguous (its 512-bit session
key also matches the SG and AX72 schemes), but the router's 1024-bit
password key identifies the classic `TplinkRouter` client, so `detect`
puts that first. `detect --login --save` tries each candidate once and
remembers the one that works. On an AX20 you can skip that and run
`cli-anything-tplink config set client TplinkRouter`.
You can also set it by hand: `cli-anything-tplink config set client <name>`.

## Commands

| Command | Does |
|---------|------|
| `detect [--login] [--save]` | Fingerprint the router (no credentials unless `--login`) |
| `auth test` | Log in and out |
| `info` | Model, hardware, firmware |
| `status [--devices]` | WAN/LAN IPs, CPU/mem, client counts, Wi-Fi state |
| `wan` | IPv4 WAN details (gateway, DNS, netmask) |
| `clients list [--kind all\|wifi\|wired\|guest\|iot]` | Connected devices |
| `devices [--offline] [--sort ip\|name\|traffic\|online] [--no-vendors]` | Full inventory: clients + DHCP leases + reservations, manufacturer, address source, warnings |
| `devices update-vendors [--from FILE\|URL]` | Install the public MAC vendor list for offline lookups |
| `wifi list` | On/off state for each network |
| `wifi get --band 2g\|5g [--network guest] [--show-password]` | SSID, encryption, channel |
| `wifi on\|off --band 2g [--band 5g] [--network guest]` | Toggle networks |
| `dhcp leases` | DHCP leases |
| `dhcp reservations list\|add MAC IP\|update MAC [--ip IP] [--comment C] [--enable\|--disable]\|delete MAC` | Static IPs (updates are re-read and verified) |
| `port-forwards [list]` / `port-forwards update NAME [--ip IP] [--enable\|--disable]` | Port-forwarding rules (updates verified) |
| `access blocked\|block MAC\|unblock MAC` | Access control |
| `reboot [--yes]` | Reboot |
| `config set\|unset\|show` | Settings |

Add `--json` before the command for machine-readable output. Run with no
command for an interactive REPL.

## Manufacturer lookup

`devices update-vendors` downloads Wireshark's copy of the public IEEE
vendor list to `~/.config/cli-anything-tplink/manuf`. Lookups then run
locally: no MAC address is ever sent anywhere. Randomised/virtual MACs
(phones, Macs, Docker) are shown as "(private address)".

## Notes

- TP-Link allows **one admin session at a time**. Each command logs in and
  out, so running it will sign you out of the router's web page (and
  vice-versa).
- Repeated wrong passwords lock the web login for a while. `client=auto`
  makes at most one login attempt per command.
- Not every firmware supports every command; unsupported ones fail with a
  clear error rather than guessing.
