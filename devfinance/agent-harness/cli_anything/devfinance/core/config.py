"""~/.cli-anything-devfinance/config.json

{
  "base_currency": "USD",
  "fx": {"EUR": "1.08"},                       # 1 EUR = 1.08 USD. You set it. Never fetched.
  "cash": {"amount": "12000", "currency": "USD"},
  "sources": ["stripe", "hetzner", "porkbun"]
}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

KNOWN_SOURCES = ["stripe", "hetzner", "porkbun"]


@dataclass(frozen=True)
class Config:
    base_currency: str = "USD"
    fx: dict = field(default_factory=dict)
    cash: tuple | None = None
    sources: list = field(default_factory=lambda: list(KNOWN_SOURCES))

    @classmethod
    def load(cls, path: Path) -> "Config":
        path = Path(path)
        if not path.is_file():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        sources = raw.get("sources", KNOWN_SOURCES)
        bad = [s for s in sources if s not in KNOWN_SOURCES]
        if bad:
            raise ValueError(f"Unknown source(s) in config: {', '.join(bad)}. Known: {', '.join(KNOWN_SOURCES)}")
        cash = raw.get("cash")
        fx = {str(k).upper(): Decimal(str(v)) for k, v in (raw.get("fx") or {}).items()}
        bad_fx = [k for k, v in fx.items() if not v > 0]
        if bad_fx:
            raise ValueError(f"fx rates must be > 0. Fix {', '.join(bad_fx)} in config.json.")
        return cls(
            base_currency=str(raw.get("base_currency", "USD")).upper(),
            fx=fx,
            cash=(Decimal(str(cash["amount"])), str(cash["currency"]).upper()) if cash else None,
            sources=list(dict.fromkeys(sources)),
        )
