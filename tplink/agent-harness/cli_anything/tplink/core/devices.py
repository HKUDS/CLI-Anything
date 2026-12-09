"""Merged device inventory: live clients + DHCP leases + reservations,
with an optional OFFLINE manufacturer lookup (no MAC ever leaves the machine).

The vendor database is Wireshark's `manuf` file (public IEEE OUI data),
stored at ~/.config/cli-anything-tplink/manuf by `devices update-vendors`.
"""
from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Iterable, Optional

from cli_anything.tplink.utils.tplink_backend import CONFIG_DIR, to_dict

VENDOR_DB = CONFIG_DIR / "manuf"
VENDOR_URL = "https://www.wireshark.org/download/automated/data/manuf"
SORT_KEYS = ("ip", "name", "traffic", "online")
PRIVATE = "(private address)"


# ── MAC helpers ────────────────────────────────────────────────────────


def norm_mac(mac: str) -> str:
    hexs = mac.replace(":", "").replace("-", "").replace(".", "").upper()
    if len(hexs) != 12 or any(c not in "0123456789ABCDEF" for c in hexs):
        raise ValueError(f"Not a MAC address: {mac}")
    return "-".join(hexs[i:i + 2] for i in range(0, 12, 2))


def is_private_mac(mac: str) -> bool:
    """Locally administered bit set: randomised (phones, Macs) or virtual (Docker)."""
    return bool(int(norm_mac(mac)[:2], 16) & 0x02)


# ── Vendor database ────────────────────────────────────────────────────


def parse_vendor_db(lines: Iterable[str]) -> dict:
    """Parse Wireshark `manuf`: PREFIX[/bits] <tab> short <tab> long name."""
    db: dict = {}
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 2:
            continue
        pfx = parts[0].strip()
        name = (parts[2] if len(parts) > 2 and parts[2].strip() else parts[1]).strip()
        bits = 24
        if "/" in pfx:
            pfx, b = pfx.split("/", 1)
            bits = int(b)
        hexs = pfx.replace(":", "").replace("-", "").ljust(12, "0")[:12]
        try:
            value = int(hexs, 16)
        except ValueError:
            continue
        db[(bits, value >> (48 - bits))] = name
    return db


def load_vendor_db(path: Optional[Path] = None) -> Optional[dict]:
    path = Path(path or VENDOR_DB)
    if not path.exists():
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse_vendor_db(f)


def vendor_for(mac: str, db: Optional[dict]) -> Optional[str]:
    if is_private_mac(mac):
        return PRIVATE
    if not db:
        return None
    value = int(norm_mac(mac).replace("-", ""), 16)
    for bits in (36, 28, 24):  # most specific block first
        name = db.get((bits, value >> (48 - bits)))
        if name:
            return name
    return None


def download_vendor_db(dest: Optional[Path] = None, source: Optional[str] = None) -> dict:
    """Fetch the public vendor list (or copy a local file). Sends no MACs."""
    import shutil

    dest = Path(dest or VENDOR_DB)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    if source and not source.startswith(("http://", "https://")):
        shutil.copyfile(source, tmp)
    else:
        import requests
        resp = requests.get(source or VENDOR_URL, timeout=120)
        resp.raise_for_status()
        tmp.write_bytes(resp.content)
    with open(tmp, encoding="utf-8", errors="replace") as f:
        entries = len(parse_vendor_db(f))
    if entries < 1000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Vendor list looks wrong ({entries} entries); keeping the old one")
    tmp.replace(dest)
    return {"path": str(dest), "entries": entries, "source": source or VENDOR_URL}


# ── Merge ──────────────────────────────────────────────────────────────


def _name(*candidates) -> Optional[str]:
    for c in candidates:
        if c and str(c).strip() not in ("", "UNKNOWN", "--"):
            return str(c).strip()
    return None


def human_duration(seconds) -> Optional[str]:
    if seconds is None:
        return None
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def human_bytes(n) -> Optional[str]:
    if n is None:
        return None
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _ip_key(ip):
    try:
        return (0, ipaddress.ip_address(ip))
    except (ValueError, TypeError):
        return (1, ipaddress.ip_address("0.0.0.0"))


def merge(devices: list[dict], leases: list[dict], reservations: list[dict],
          vendor_db: Optional[dict] = None, include_offline: bool = False,
          sort: str = "ip") -> list[dict]:
    """One row per MAC. `devices`, `leases`, `reservations` are to_dict() output."""
    if sort not in SORT_KEYS:
        raise ValueError(f"sort must be one of {SORT_KEYS}")
    L = {norm_mac(x["macaddr"]): x for x in leases}
    R = {norm_mac(x["macaddr"]): x for x in reservations}
    rows, seen = [], set()

    def address(mac, ip):
        res, lease = R.get(mac), L.get(mac)
        info = {"address_source": "static", "reserved_ip": None,
                "reservation_enabled": None, "lease_remaining": None}
        if lease:
            info.update(address_source="dhcp", lease_remaining=lease.get("lease_time"))
        if res:
            info.update(reserved_ip=res.get("ipaddr"), reservation_enabled=res.get("enabled"))
            if res.get("enabled") and res.get("ipaddr") == ip:
                info["address_source"] = "reserved"
        return info

    def notes(mac, ip, info):
        out = []
        if info["reserved_ip"] and info["reserved_ip"] != ip:
            out.append(f"reservation is for {info['reserved_ip']}")
        if info["reserved_ip"] and info["reservation_enabled"] is False:
            out.append("reservation disabled")
        if mac.startswith("02-42-"):
            out.append("Docker container")
        return out

    for d in devices:
        mac = norm_mac(d["macaddr"])
        if mac in seen:
            continue
        seen.add(mac)
        ip = d.get("ipaddr")
        info = address(mac, ip)
        rows.append({
            "ipaddr": ip,
            "hostname": _name(d.get("hostname"), L.get(mac, {}).get("hostname"),
                              R.get(mac, {}).get("hostname")),
            "macaddr": mac,
            "vendor": vendor_for(mac, vendor_db),
            "private_mac": is_private_mac(mac),
            "online": True,
            "connection": d.get("type"),
            "online_seconds": d.get("online_time"),
            "online_for": human_duration(d.get("online_time")),
            "traffic_bytes": d.get("traffic_usage"),
            "traffic": human_bytes(d.get("traffic_usage")),
            "down_speed": d.get("down_speed"),
            "up_speed": d.get("up_speed"),
            "signal": d.get("signal"),
            "ssid": d.get("ssid"),
            **info,
            "notes": notes(mac, ip, info),
        })

    if include_offline:
        for mac in sorted(set(L) | set(R)):
            if mac in seen:
                continue
            lease, res = L.get(mac, {}), R.get(mac, {})
            ip = lease.get("ipaddr") or res.get("ipaddr")
            info = address(mac, ip)
            rows.append({
                "ipaddr": ip,
                "hostname": _name(lease.get("hostname"), res.get("hostname")),
                "macaddr": mac,
                "vendor": vendor_for(mac, vendor_db),
                "private_mac": is_private_mac(mac),
                "online": False,
                "connection": None,
                "online_seconds": None, "online_for": None,
                "traffic_bytes": None, "traffic": None,
                "down_speed": None, "up_speed": None, "signal": None, "ssid": None,
                **info,
                "notes": notes(mac, ip, info),
            })

    keyfn = {
        "ip": lambda r: _ip_key(r["ipaddr"]),
        "name": lambda r: ((r["hostname"] or "~").lower(), _ip_key(r["ipaddr"])),
        "traffic": lambda r: -(r["traffic_bytes"] or 0),
        "online": lambda r: -(r["online_seconds"] or 0),
    }[sort]
    return sorted(rows, key=keyfn)


def inventory(router, vendor_db: Optional[dict] = None, include_offline: bool = False,
              sort: str = "ip") -> dict:
    """Gather everything in one logged-in session and merge it."""
    devices = to_dict(router.get_status().devices)
    warnings = []
    leases = reservations = []
    try:
        leases = to_dict(router.get_ipv4_dhcp_leases())
    except Exception as e:  # not every firmware exposes leases
        warnings.append(f"DHCP leases unavailable: {e}")
    try:
        reservations = to_dict(router.get_ipv4_reservations())
    except Exception as e:
        warnings.append(f"Reservations unavailable: {e}")
    rows = merge(devices, leases, reservations, vendor_db, include_offline, sort)
    if vendor_db is None:
        warnings.append("No vendor list; run `cli-anything-tplink devices update-vendors` for manufacturers")
    return {
        "online": sum(1 for r in rows if r["online"]),
        "offline": sum(1 for r in rows if not r["online"]),
        "devices": rows,
        "warnings": warnings,
    }
