"""Renewal forecast: which domains expire soon and what renewing them costs.

Uses the public /pricing/get renewal price per TLD. Real renewal price for
a given domain can differ (premium names, promos). `domain renew --dry-run`
gets the exact server quote.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from cli_anything.porkbun.core.money import to_cents


def _expire(d: dict) -> date | None:
    raw = str(d.get("expireDate") or "")[:10]
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def renewal_forecast(domains: list[dict], pricing: dict, days: int, today: date) -> dict:
    horizon = today + timedelta(days=days)
    rows, unknown = [], []
    total = auto_total = 0
    for d in domains:
        exp = _expire(d)
        if exp is None or exp > horizon:
            continue
        tld = (d.get("tld") or d["domain"].rsplit(".", 1)[-1]).lower()
        price = (pricing.get(tld) or {}).get("renewal")
        cents = to_cents(price) if price else None
        auto = bool(int(d.get("autoRenew") or 0))
        if cents is None:
            unknown.append(d["domain"])
        else:
            total += cents
            if auto:
                auto_total += cents
        rows.append({"domain": d["domain"], "expireDate": exp.isoformat(),
                     "auto_renew": auto, "renewal_cents": cents})
    rows.sort(key=lambda r: r["expireDate"])
    return {"days": days, "total_cents": total, "auto_renew_cents": auto_total,
            "domains": rows, "unknown_tld": unknown}
