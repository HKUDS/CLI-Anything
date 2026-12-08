"""Month, burn, runway. Pure functions over Line records.

fx[CUR] = base units per 1 CUR, set by the user. A currency without a rate
is reported in missing_fx and the base-currency total is None. No guessing.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import fmt
from cli_anything.devfinance.core.config import UNASSIGNED
from cli_anything.devfinance.core.coverage import gaps
from cli_anything.devfinance.core.projects import index, resolve


def totals(lines: list[Line]) -> dict:
    out: dict = {"revenue": {}, "spend": {}}
    for x in lines:
        bucket = out[x.kind]
        bucket[x.currency] = bucket.get(x.currency, Decimal(0)) + x.amount
    return out


def to_base(per_cur: dict, base: str, fx: dict):
    total, missing = Decimal(0), []
    for cur, amt in sorted(per_cur.items()):
        if cur == base:
            total += amt
        elif cur in fx:
            total += amt * fx[cur]
        else:
            missing.append(cur)
    return (None if missing else total), missing


def _strs(d: dict) -> dict:
    return {k: fmt(v, k) for k, v in sorted(d.items())}


def month_report(lines: list[Line], base: str, fx: dict) -> dict:
    t = totals(lines)
    rev, miss_r = to_base(t["revenue"], base, fx)
    spend, miss_s = to_base(t["spend"], base, fx)
    missing = sorted(set(miss_r) | set(miss_s))  # net needs both sides
    by_source: dict = {}
    for src in sorted({x.source for x in lines}):
        st = totals([x for x in lines if x.source == src])
        by_source[src] = {"revenue": _strs(st["revenue"]), "spend": _strs(st["spend"])}
    return {
        "base_currency": base,
        "revenue": _strs(t["revenue"]),
        "spend": _strs(t["spend"]),
        "revenue_base": None if rev is None else fmt(rev, base),
        "spend_base": None if spend is None else fmt(spend, base),
        "net_base": None if missing else fmt(rev - spend, base),
        "missing_fx": missing,
        "estimate": any(x.estimate for x in lines),
        "by_source": by_source,
    }


def project_report(lines: list[Line], base: str, fx: dict, projects: dict) -> dict:
    """month_report's revenue / spend / net, split per project. Same FX rule:
    each side needs its own rates, net needs both. `unassigned` always present.
    Projects sum to month_report totals, since every line lands in one project."""
    idx = index(projects)
    groups: dict = {UNASSIGNED: []}
    for name in projects:
        groups.setdefault(name, [])
    for x in lines:
        groups.setdefault(resolve(x, idx), []).append(x)
    out, missing = {}, set()
    for name in sorted(groups):
        t = totals(groups[name])
        rev, mr = to_base(t["revenue"], base, fx)
        spend, ms = to_base(t["spend"], base, fx)
        missing |= set(mr) | set(ms)
        out[name] = {"revenue_base": None if rev is None else fmt(rev, base),
                     "spend_base": None if spend is None else fmt(spend, base),
                     "net_base": None if rev is None or spend is None else fmt(rev - spend, base),
                     "lines": len(groups[name])}
    return {"base_currency": base, "projects": out, "missing_fx": sorted(missing),
            "estimate": any(x.estimate for x in lines)}


def burn(month_snaps: dict, months: int, base: str, fx: dict, expected=()) -> dict:
    """Average over the last N months. A month whose snapshot has source errors
    is left out (listed in incomplete_months): a missing spend source would
    read as zero spend and overstate runway. So is a month pulled before a
    source in `expected` (the current config) was enabled."""
    window = sorted(month_snaps)[-months:] if months > 0 else []
    incomplete = {m: sorted(gaps(month_snaps[m], expected)) for m in window
                  if gaps(month_snaps[m], expected)}
    used = [m for m in window if m not in incomplete]
    revs, spends, miss_r, miss_s, estimate = [], [], set(), set(), False
    for m in used:
        lines = [Line.from_dict(d) for d in month_snaps[m]["lines"]]
        estimate = estimate or any(x.estimate for x in lines)
        t = totals(lines)
        r, mr = to_base(t["revenue"], base, fx)
        s, ms = to_base(t["spend"], base, fx)
        miss_r |= set(mr)
        miss_s |= set(ms)
        revs.append(r)
        spends.append(s)
    # Each side needs only its own rates; net needs both.
    avg_r = sum(revs) / len(revs) if used and not miss_r else None
    avg_s = sum(spends) / len(spends) if used and not miss_s else None
    net = avg_r - avg_s if avg_r is not None and avg_s is not None else None
    return {
        "base_currency": base,
        "months_used": used,
        "incomplete_months": incomplete,
        "avg_revenue_base": None if avg_r is None else fmt(avg_r, base),
        "avg_spend_base": None if avg_s is None else fmt(avg_s, base),
        "avg_net_base": None if net is None else fmt(net, base),
        "avg_net_exact": None if net is None else str(net),  # runway uses this, not the rounded one
        "missing_fx": sorted(miss_r | miss_s),
        "estimate": estimate,  # any list-price / forecast line in the months used
    }


def runway(cash_base: Decimal, avg_net_base: Decimal) -> dict:
    if avg_net_base >= 0:
        return {"months": None, "status": "profitable"}
    months = (cash_base / -avg_net_base).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return {"months": str(months), "status": "burning"}
