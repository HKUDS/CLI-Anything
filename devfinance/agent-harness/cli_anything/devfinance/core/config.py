"""~/.cli-anything-devfinance/config.json

{
  "base_currency": "USD",
  "fx": {"EUR": "1.08"},                       # 1 EUR = 1.08 USD. You set it. Never fetched.
  "cash": {"amount": "12000", "currency": "USD"},
  "sources": ["stripe", "hetzner", "porkbun"],  # add aws, openai, github, vercel to read them
  "github": {"org": "my-org"},                  # or {"user": "me"}, needed by the github source
  "stripe_live": true,                          # STRIPE_API_KEY is live: pass --live to its read
  "projects": {                                 # optional, see core/projects.py
    "myapp": {"stripe": ["product:prod_123"], "porkbun": ["domain:myapp.com"], "hetzner": ["server:42"]}
  }
}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

KNOWN_SOURCES = ["stripe", "hetzner", "porkbun", "aws", "openai", "github", "vercel"]
# Default when config has no "sources". The spend-only sources are opt-in, so
# a pull never fails on a harness you never installed.
DEFAULT_SOURCES = ["stripe", "hetzner", "porkbun"]
# Billed by calendar month: can be asked for a past month (pull --month).
BILLED_SOURCES = ["aws", "openai", "github", "vercel"]
UNASSIGNED = "unassigned"


def _projects(raw) -> dict:
    """{"name": {"source": ["id", ...]}} → checked copy. One id under two
    projects for the same source is refused: a line can't belong to both."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("projects must be an object: {\"name\": {\"source\": [\"id\", ...]}}")
    seen: dict = {}
    out: dict = {}
    for name, by_source in raw.items():
        if not isinstance(name, str) or not name or name == UNASSIGNED:
            raise ValueError(f"project name {name!r} not allowed")
        if not isinstance(by_source, dict):
            raise ValueError(f"projects.{name} must be an object of source -> [ids]")
        out[name] = {}
        for src, ids in by_source.items():
            if src not in KNOWN_SOURCES:
                raise ValueError(f"projects.{name}: unknown source {src!r}. Known: {', '.join(KNOWN_SOURCES)}")
            if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids):
                raise ValueError(f"projects.{name}.{src} must be a list of non-empty strings")
            for i in ids:
                other = seen.get((src, i))
                if other is not None and other != name:
                    raise ValueError(f"{src} id {i!r} is under both {other!r} and {name!r} in projects. "
                                     "Keep it under one.")
                seen[(src, i)] = name
            out[name][src] = list(dict.fromkeys(ids))
    return out


def _github(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) != 1 or next(iter(raw)) not in ("org", "user") \
            or not isinstance(next(iter(raw.values())), str):
        raise ValueError('github must be {"org": "name"} or {"user": "name"}')
    return dict(raw)


def _flag(raw: dict, name: str) -> bool:
    v = raw.get(name, False)
    if not isinstance(v, bool):
        raise ValueError(f"{name} must be true or false, got {v!r}")
    return v


@dataclass(frozen=True)
class Config:
    base_currency: str = "USD"
    fx: dict = field(default_factory=dict)
    cash: tuple | None = None
    sources: list = field(default_factory=lambda: list(DEFAULT_SOURCES))
    projects: dict = field(default_factory=dict)
    github: dict = field(default_factory=dict)
    stripe_live: bool = False

    @classmethod
    def load(cls, path: Path) -> "Config":
        path = Path(path)
        if not path.is_file():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object, got {type(raw).__name__}.")
        sources = raw.get("sources", DEFAULT_SOURCES)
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
            projects=_projects(raw.get("projects")),
            github=_github(raw.get("github")),
            stripe_live=_flag(raw, "stripe_live"),
        )
