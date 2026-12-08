"""Shared reader for the #791 spend harnesses (aws-cost, openai-billing,
github-billing, vercel). They all print the same `spend month` JSON:

    {"month", "currency", "complete", "estimate", "total",
     "lines": [{"item", "amount", "project"}]}

item in the ledger = "<item>" or "<item> @<project>", so each line keeps a
unique `<source> <item> <month>` Firefly description.

Month not final yet (complete: false) → PartialSource: lines kept, the
snapshot is incomplete, burn leaves the month out. `pull --month M` once
the vendor has settled fills it in.
"""

from __future__ import annotations

from decimal import Decimal

from cli_anything.devfinance.core.coverage import need
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.runner import PartialSource


def fetch(name: str, exe: str, run, month: str, extra=()) -> list[Line]:
    out = run(exe, ["spend", "month", "--month", month, *extra])
    if need(out, "month", str) != month:
        raise ValueError(f"asked for {month}, got {out['month']}")
    cur = need(out, "currency", str)
    complete = need(out, "complete", bool)
    lines, total = [], Decimal(0)
    for x in need(out, "lines", list):
        item = need(x, "item", str)
        if "project" not in x:
            raise KeyError("line has no 'project' field (sibling CLI too old or broken?)")
        project = x["project"]
        if project is not None and (not isinstance(project, str) or not project):
            raise TypeError(f"line project is {project!r}")
        amount = Decimal(need(x, "amount", str))
        total += amount
        lines.append(Line(name, "spend", month, item if project is None else f"{item} @{project}",
                          amount, cur, not complete, project))
    if total != Decimal(need(out, "total", str)):
        raise ValueError(f"lines sum to {total}, reply total is {out['total']}")
    if not complete:
        raise PartialSource(lines, f"{name}: {month} not final yet. Once it settles, run "
                                   f"`cli-anything-devfinance pull --month {month}`.")
    return lines
