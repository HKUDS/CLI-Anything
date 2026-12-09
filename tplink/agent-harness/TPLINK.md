# TP-Link Harness — SOP

## Backend

Archer routers serve a LuCI-based web UI at `http://<router>/cgi-bin/luci/`.
Login exchanges RSA keys, then encrypts each request with AES and signs it;
the session token (`stok`) is valid until logout. `tplinkrouterc6u`
implements this for many model families; the AX20 belongs to the classic
LuCI family (`TplinkRouter` client).

No firmware source is available, so the library is the "backend engine"
for this harness, the way a GUI app's scripting API is for others.

## Mapping web UI → CLI

| Web UI page | Library call | CLI |
|-------------|--------------|-----|
| Network Map / Status | `get_status()` | `status`, `clients list`, `wifi list` |
| Advanced → System → Firmware | `get_firmware()` | `info` |
| Advanced → Network → Internet | `get_ipv4_status()` | `wan` |
| Wireless / Guest Network | `get_wifi()`, `set_wifi()` | `wifi get/on/off` |
| Network → DHCP Server | `get_ipv4_dhcp_leases()`, `*_ipv4_reservation()` | `dhcp ...` |
| NAT Forwarding → Virtual Servers | `get_ipv4_port_forwards()` | `port-forwards` |
| Security → Access Control | `*_blocked_devices()`, `block_device()` | `access ...` |
| System → Reboot | `reboot()` | `reboot` |

## Design decisions

- **Login per command, always logout** (`router_session`): the router has one
  admin slot; holding it would lock the user out of the web UI.
- **`client=auto` uses `get_client_safe`**: passive fingerprint, then one
  login. The library's `get_client` tries many clients and can trip the
  login-failure lockout.
- **Secrets**: password from `--password` > `TPLINK_PASSWORD` > config
  (0600). Wi-Fi passwords are masked unless `--show-password`.
- **Destructive ops** (`reboot`, `reservations delete`) need `--yes` when not
  on a TTY or in `--json` mode.
