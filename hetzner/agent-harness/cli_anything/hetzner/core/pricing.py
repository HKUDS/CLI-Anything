"""Hetzner prices. Strings like "4.5100000000" -> Decimal.

Each server type has a price per location. You pay the lower of hourly
usage and the monthly price, so monthly = upper bound per server.
Gross includes VAT. Currency = project owner's account currency (/pricing).

A public IPv4 is a Primary IP, billed on top of the server type. Hetzner
creates one by default when public_net isn't sent. Price per location in
/pricing -> primary_ips[type=ipv4].
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def fmt(value: Decimal, currency: str, places: int = 2) -> str:
    q = Decimal(1).scaleb(-places)
    return f"{value.quantize(q, rounding=ROUND_HALF_UP)} {currency}"


def type_price(server_type: dict, location: str) -> dict:
    for p in server_type.get("prices") or []:
        if p.get("location") == location:
            return {
                "monthly_net": Decimal(p["price_monthly"]["net"]),
                "monthly_gross": Decimal(p["price_monthly"]["gross"]),
                "hourly_net": Decimal(p["price_hourly"]["net"]),
                "hourly_gross": Decimal(p["price_hourly"]["gross"]),
            }
    have = ", ".join(sorted(p.get("location", "?") for p in server_type.get("prices") or []))
    raise ValueError(
        f"{server_type.get('name')} has no price in {location}. Available: {have or 'none'}"
    )


def ipv4_price(pricing: dict, location: str) -> dict:
    """Monthly price of one primary IPv4 in a location, from GET /pricing -> pricing."""
    for t in pricing.get("primary_ips") or []:
        if t.get("type") != "ipv4":
            continue
        for p in t.get("prices") or []:
            if p.get("location") == location:
                return {"monthly_net": Decimal(p["price_monthly"]["net"]),
                        "monthly_gross": Decimal(p["price_monthly"]["gross"]),
                        "hourly_gross": Decimal(p["price_hourly"]["gross"])}
    raise ValueError(f"No primary IPv4 price for {location} in /pricing. Can't check the budget.")


def _has_ipv4(server: dict) -> bool:
    return bool((server.get("public_net") or {}).get("ipv4"))


def _has_price(server_type: dict | None, location: str) -> bool:
    return any(p.get("location") == location for p in (server_type or {}).get("prices") or [])


def fleet_cost(servers: list[dict], pricing: dict, catalog=None) -> dict:
    """Monthly upper bound per server: type price + attached primary IPv4.

    The server_type embedded in GET /servers carries prices. If it has none
    for the server's location, catalog() (name -> type from /server_types,
    the source create prices from) is asked. Neither has it → ValueError.
    """
    gross = net = Decimal(0)
    rows = []
    types = None
    for s in servers:
        loc = (s.get("location") or {}).get("name")
        stype = s["server_type"]
        if not _has_price(stype, loc) and catalog is not None:
            types = types if types is not None else catalog()
            stype = types.get(stype.get("name")) or stype
        p = type_price(stype, loc)
        ip = ipv4_price(pricing, loc) if _has_ipv4(s) else {"monthly_net": Decimal(0), "monthly_gross": Decimal(0)}
        gross += p["monthly_gross"] + ip["monthly_gross"]
        net += p["monthly_net"] + ip["monthly_net"]
        rows.append({
            "id": s["id"], "name": s["name"], "status": s.get("status"),
            "type": s["server_type"].get("name"), "location": loc,
            "ipv4": (((s.get("public_net") or {}).get("ipv4")) or {}).get("ip"),
            "monthly_gross": p["monthly_gross"] + ip["monthly_gross"],
            "ipv4_monthly_gross": ip["monthly_gross"],
            "labels": dict(s.get("labels") or {}),
        })
    return {"total_monthly_gross": gross, "total_monthly_net": net, "servers": rows}
