"""Revenue from cli-anything-stripe: list-price MRR per product and currency (estimate).

`report mrr --by product` (#792). project = product metadata.project.
"""

from __future__ import annotations

from cli_anything.devfinance.core.coverage import need
from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import minor_to_decimal

NAME = "stripe"
EXE = "cli-anything-stripe"


def fetch(run, month: str) -> list[Line]:
    out = run(EXE, ["report", "mrr", "--by", "product"])
    lines = []
    for r in need(out, "by_product", list):
        cur = need(r, "currency", str)
        lines.append(Line(NAME, "revenue", month, f"product:{need(r, 'product', str)}",
                          minor_to_decimal(need(r, "mrr", int), cur), cur, True, r.get("project") or None))
    return lines
