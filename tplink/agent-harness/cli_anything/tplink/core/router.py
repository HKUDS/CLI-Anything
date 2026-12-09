"""Router operations. Each function takes an authorized client from
`tplink_backend.router_session` and returns plain JSON-friendly data."""
from __future__ import annotations

from typing import Any, Optional

from cli_anything.tplink.utils.tplink_backend import to_dict

NETWORKS = ("host", "guest")
BANDS = ("2g", "5g", "5g2", "6g")
CLIENT_KINDS = ("all", "wifi", "wired", "guest", "iot")

_BAND_SUFFIX = {"2g": "2G", "5g": "5G", "5g2": "5G_2", "6g": "6G"}


def connection_for(network: str, band: str):
    """Map ('host'|'guest', '2g'|'5g'|...) to the library's Connection enum."""
    from tplinkrouterc6u import Connection

    if network not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS}")
    if band not in BANDS:
        raise ValueError(f"band must be one of {BANDS}")
    return Connection[f"{network.upper()}_{_BAND_SUFFIX[band]}"]


def _supported(router, method: str) -> None:
    if not callable(getattr(router, method, None)):
        raise RuntimeError(f"{type(router).__name__} does not support {method}")


# ── Read-only ──────────────────────────────────────────────────────────


def info(router) -> dict:
    fw = to_dict(router.get_firmware())
    return {**fw, "client": type(router).__name__, "host": router.host}


def status(router, include_devices: bool = False) -> dict:
    data = to_dict(router.get_status())
    devices = data.pop("devices", [])
    if include_devices:
        data["devices"] = devices
    # Drop fields the router didn't report (bands it doesn't have, etc.).
    return {k: v for k, v in data.items() if v is not None}


def _kind_matches(device: dict, kind: str) -> bool:
    if kind == "all":
        return True
    conn = device.get("type") or ""
    if kind == "wired":
        return conn == "wired"
    if kind == "wifi":
        return conn.startswith("host_")
    if kind == "guest":
        return conn.startswith("guest_")
    if kind == "iot":
        return conn.startswith("iot_")
    return False


def clients(router, kind: str = "all") -> list[dict]:
    if kind not in CLIENT_KINDS:
        raise ValueError(f"kind must be one of {CLIENT_KINDS}")
    devices = to_dict(router.get_status().devices)
    out = []
    for d in devices:
        if not _kind_matches(d, kind):
            continue
        out.append({k: v for k, v in d.items() if v is not None})
    return sorted(out, key=lambda d: (d.get("type", ""), d.get("hostname") or "", d.get("ipaddr") or ""))


def wan(router) -> dict:
    return {k: v for k, v in to_dict(router.get_ipv4_status()).items() if v is not None}


def wifi_get(router, network: str, band: str, show_password: bool = False) -> dict:
    _supported(router, "get_wifi")
    conn = connection_for(network, band)
    data = to_dict(router.get_wifi(conn))
    if not show_password:
        for key in ("psk_key", "portal_password"):
            if data.get(key):
                data[key] = "********"
    return {"network": network, "band": band, **data}


def wifi_overview(router) -> list[dict]:
    """Enabled/disabled state of every Wi-Fi network, from the status page."""
    st = router.get_status()
    out = []
    for network, prefix in (("host", "wifi"), ("guest", "guest")):
        for band, suffix in (("2g", "2g"), ("5g", "5g"), ("5g2", "5g_2"), ("6g", "6g")):
            value = getattr(st, f"{prefix}_{suffix}_enable", None)
            if value is not None:
                out.append({"network": network, "band": band, "enabled": value})
    return out


def dhcp_leases(router) -> list[dict]:
    _supported(router, "get_ipv4_dhcp_leases")
    return to_dict(router.get_ipv4_dhcp_leases())


def reservations(router) -> list[dict]:
    _supported(router, "get_ipv4_reservations")
    return to_dict(router.get_ipv4_reservations())


def port_forwards(router) -> list[dict]:
    _supported(router, "get_ipv4_port_forwards")
    return to_dict(router.get_ipv4_port_forwards())


def blocked_devices(router) -> list[dict]:
    _supported(router, "get_blocked_devices")
    return to_dict(router.get_blocked_devices())


# ── Changes ────────────────────────────────────────────────────────────


def wifi_set(router, network: str, band: str, enable: bool) -> dict:
    conn = connection_for(network, band)
    router.set_wifi(conn, enable)
    return {"network": network, "band": band, "enabled": enable}


def reservation_add(router, mac: str, ip: str, comment: str = "") -> dict:
    _supported(router, "add_ipv4_reservation")
    router.add_ipv4_reservation(mac, ip, comment)
    return {"macaddr": mac, "ipaddr": ip, "comment": comment, "added": True}


def reservation_update(router, mac: str, ip: Optional[str] = None, comment: Optional[str] = None,
                       enable: Optional[bool] = None) -> dict:
    _supported(router, "update_ipv4_reservation")
    if ip is None and comment is None and enable is None:
        raise ValueError("Nothing to update: pass --ip, --comment, --enable or --disable")
    # The library re-reads the table and raises if the change didn't persist.
    row = router.update_ipv4_reservation(mac, ipaddr=ip, comment=comment, enable=enable)
    return {**to_dict(row), "updated": True}


def port_forward_update(router, name: str, ip: Optional[str] = None,
                        enable: Optional[bool] = None) -> dict:
    _supported(router, "update_ipv4_port_forward")
    if ip is None and enable is None:
        raise ValueError("Nothing to update: pass --ip, --enable or --disable")
    router.update_ipv4_port_forward(name, ipaddr=ip, enable=enable)
    # The library doesn't verify forwards, so re-read and check ourselves.
    rules = to_dict(router.get_ipv4_port_forwards())
    row = next((r for r in rules if r.get("name") == name), None)
    if row is None:
        raise RuntimeError(f"Port forward '{name}' missing after update")
    if (ip is not None and row.get("ipaddr") != ip) or (enable is not None and row.get("enabled") != enable):
        raise RuntimeError(f"Router accepted the update of '{name}' but did not store it: {row}")
    return {**row, "updated": True}


def reservation_delete(router, mac: str) -> dict:
    _supported(router, "delete_ipv4_reservation")
    router.delete_ipv4_reservation(mac)
    return {"macaddr": mac, "deleted": True}


def block(router, mac: str, name: str = "") -> dict:
    _supported(router, "block_device")
    router.block_device(mac, name)
    return {"macaddr": mac, "blocked": True}


def unblock(router, mac: str) -> dict:
    _supported(router, "unblock_device")
    router.unblock_device(mac)
    return {"macaddr": mac, "blocked": False}


def reboot(router) -> dict:
    router.reboot()
    return {"rebooting": True, "note": "Router will be unreachable for 1-2 minutes."}
