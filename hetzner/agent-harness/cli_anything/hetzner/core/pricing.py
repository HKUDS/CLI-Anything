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
                        "monthly_gross": Decimal(p["price_monthly"]["gross"])}
    raise ValueError(f"No primary IPv4 price for {location} in /pricing. Can't check the budget.")


def _has_ipv4(server: dict) -> bool:
    return bool((server.get("public_net") or {}).get("ipv4"))


def fleet_cost(servers: list[dict], pricing: dict) -> dict:
    """Monthly upper bound per server: type price + attached primary IPv4."""
    gross = net = Decimal(0)
    rows = []
    for s in servers:
        loc = (s.get("location") or {}).get("name")
        p = type_price(s["server_type"], loc)
        ip = ipv4_price(pricing, loc) if _has_ipv4(s) else {"monthly_net": Decimal(0), "monthly_gross": Decimal(0)}
        gross += p["monthly_gross"] + ip["monthly_gross"]
        net += p["monthly_net"] + ip["monthly_net"]
        rows.append({
            "id": s["id"], "name": s["name"], "status": s.get("status"),
            "type": s["server_type"].get("name"), "location": loc,
            "ipv4": (((s.get("public_net") or {}).get("ipv4")) or {}).get("ip"),
            "monthly_gross": p["monthly_gross"] + ip["monthly_gross"],
            "ipv4_monthly_gross": ip["monthly_gross"],
        })
    return {"total_monthly_gross": gross, "total_monthly_net": net, "servers": rows}
