"""Revenue from cli-anything-stripe: list-price MRR per product and currency (estimate).

`report mrr --by product` (#792). project = product metadata.project.
cli-anything-stripe refuses a live key without --live, reads included. Real
revenue means a live key, so config "stripe_live": true passes --live. Only
this read is ever sent with it.
"""

from __future__ import annotations

from cli_anything.devfinance.core.coverage import need
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import minor_to_decimal

NAME = "stripe"
EXE = "cli-anything-stripe"


def fetch(run, month: str, live: bool = False) -> list[Line]:
    out = run(EXE, [*(["--live"] if live else []), "report", "mrr", "--by", "product"])
    lines = []
    for r in need(out, "by_product", list):
        cur = need(r, "currency", str)
        lines.append(Line(NAME, "revenue", month, f"product:{need(r, 'product', str)}",
                          minor_to_decimal(need(r, "mrr", int), cur), cur, True, r.get("project") or None))
    return lines
