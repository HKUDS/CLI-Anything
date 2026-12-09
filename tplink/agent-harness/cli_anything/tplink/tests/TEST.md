# cli-anything-tplink — Test Plan

## Unit tests (`test_core.py`)

No router required. A `FakeRouter` returns the library's real dataclasses
(`Status`, `Device`, `Firmware`, `WifiStatus`, ...), so serialization is
tested against the real types.

| Area | What is covered |
|------|-----------------|
| Serialization | `_macaddr`/`_ipaddr` fields exposed under public names; `None` addresses stay `None`; output is JSON-serializable |
| Probe | candidate selection for ambiguous detection; stops at first successful login; all-fail and no-candidate errors; `detect --login --save` |
| Settings | defaults; precedence CLI > env > config > defaults; config file mode 0600; value coercion; password redaction; missing-password and unknown-client errors |
| Session | logout runs on success and on error; library exceptions wrapped as `RuntimeError` |
| Core ops | band/network → `Connection` mapping; info; status null-stripping; client filtering by kind; Wi-Fi password masking; Wi-Fi overview; set_wifi call; unsupported-method error |
| Devices | MAC normalisation; private-MAC detection; vendor lookup incl. /36 blocks; merge of clients/leases/reservations; address source; notes for mismatched/disabled reservations and Docker; offline rows; sorting; vendor-list install and junk rejection; `devices` CLI with and without vendors |
| CLI | `--json` output; table output; multi-band `wifi off`; `reboot` refuses without `--yes` when non-interactive; reservation add/update; port-forward list/update (write is re-read and verified); config set/show redaction; JSON error shape |

## Live tests (`test_full_e2e.py`)

Read-only checks against a real router: `auth test`, `info`, `status`,
`clients list`, `wifi list`, `wifi get` (password stays masked).
They never change settings. They run when a password is available from
`TPLINK_PASSWORD` or the saved config:

```bash
export TPLINK_PASSWORD=...        # router admin password
export TPLINK_HOST=192.168.0.1    # optional
pytest cli_anything/tplink/tests/test_full_e2e.py -v
```

Write operations are not in the automated live suite. Used for real on the
AX20 (and verified by re-reading): `port-forwards update` (--ip, --disable),
`dhcp reservations update` (--ip, --enable), `dhcp reservations delete`.
Still only unit-tested: `wifi on/off`, `reservations add`, block/unblock, reboot.

## Results

```
60 passed — 54 unit + 6 live
Live target: Archer AX20 v1.20, firmware 1.3.6 Build 20230830, client TplinkRouter
Also checked by hand (read-only): wan, dhcp leases, dhcp reservations list,
port-forwards, access blocked, devices --offline
```
