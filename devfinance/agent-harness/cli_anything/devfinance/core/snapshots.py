"""Dated snapshots. Most sources only report "now", so history = saved pulls."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from cli_anything.devfinance.core.model import Line


def _dir(home: Path) -> Path:
    return Path(home) / "snapshots"


def save(home: Path, lines: list[Line], sources: dict, now: datetime, month: str | None = None) -> Path:
    """sources: name -> {"status", "error", "lines"} for every source the
    pull was meant to cover (see core/coverage.py). month: default the
    month of `now`; `pull --month` saves a past month's settled copy."""
    d = _dir(home)
    d.mkdir(parents=True, exist_ok=True)
    path = d / (now.strftime("%Y-%m-%dT%H-%M-%SZ") + ".json")
    path.write_text(json.dumps({
        "taken_at": now.isoformat(timespec="seconds"),
        "month": month or now.strftime("%Y-%m"),
        "lines": [x.to_dict() for x in lines],
        "sources": dict(sorted(sources.items())),
    }, indent=2), encoding="utf-8")
    return path


def load_all(home: Path) -> list[dict]:
    d = _dir(home)
    if not d.is_dir():
        return []
    snaps = [json.loads(p.read_text(encoding="utf-8")) for p in d.glob("*.json")]
    return sorted(snaps, key=lambda s: s["taken_at"])


def latest_per_month(snaps: list[dict]) -> dict:
    out: dict = {}
    for s in snaps:  # sorted ascending, later wins
        out[s["month"]] = s
    return dict(sorted(out.items()))
