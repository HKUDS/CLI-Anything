"""One money line from one source for one month."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from decimal import Decimal

KINDS = {"revenue", "spend"}
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class Line:
    source: str      # stripe, hetzner, porkbun, ...
    kind: str        # revenue | spend
    month: str       # YYYY-MM
    item: str        # MRR, server:web-1, domain:a.com
    amount: Decimal  # positive, major units
    currency: str    # ISO, upper case
    estimate: bool   # list price / forecast, not a billed amount
    project: str | None = None  # vendor's own project value (tag, label, repo, ...), raw

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"kind must be revenue or spend, got {self.kind!r}")
        if not MONTH.match(self.month):
            raise ValueError(f"month must be YYYY-MM, got {self.month!r}")
        object.__setattr__(self, "currency", self.currency.upper())
        object.__setattr__(self, "amount", Decimal(self.amount))
        if self.project is not None and (not isinstance(self.project, str) or not self.project):
            raise ValueError(f"project must be a non-empty string or None, got {self.project!r}")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["amount"] = str(self.amount)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Line":
        return cls(d["source"], d["kind"], d["month"], d["item"], Decimal(d["amount"]),
                   d["currency"], bool(d["estimate"]), d.get("project"))
