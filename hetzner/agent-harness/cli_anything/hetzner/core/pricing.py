"""Hetzner prices. Strings like "4.5100000000" -> Decimal.

Each server type has a price per location. You pay the lower of hourly
usage and the monthly price, so monthly = upper bound per server.
Gross includes VAT. Currency = project owner's account currency (/pricing).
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


def fleet_cost(servers: list[dict]) -> dict:
    gross = net = Decimal(0)
    rows = []
    for s in servers:
        loc = (s.get("location") or {}).get("name")
        p = type_price(s["server_type"], loc)
        gross += p["monthly_gross"]
        net += p["monthly_net"]
        rows.append({
            "id": s["id"], "name": s["name"], "status": s.get("status"),
            "type": s["server_type"].get("name"), "location": loc,
            "ipv4": (((s.get("public_net") or {}).get("ipv4")) or {}).get("ip"),
            "monthly_gross": p["monthly_gross"],
        })
    return {"total_monthly_gross": gross, "total_monthly_net": net, "servers": rows}
