"""Dated snapshots. Most sources only report "now", so history = saved pulls."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from cli_anything.devfinance.core.model import Line


def _dir(home: Path) -> Path:
    return Path(home) / "snapshots"


def save(home: Path, lines: list[Line], errors: dict, now: datetime, sources: list | None = None) -> Path:
    """sources = every source this pull was meant to cover (ok or in errors)."""
    d = _dir(home)
    d.mkdir(parents=True, exist_ok=True)
    path = d / (now.strftime("%Y-%m-%dT%H-%M-%SZ") + ".json")
    path.write_text(json.dumps({
        "taken_at": now.isoformat(timespec="seconds"),
        "month": now.strftime("%Y-%m"),
        "lines": [x.to_dict() for x in lines],
        "errors": errors,
        "sources": sorted(set(sources or []) | {x.source for x in lines} | set(errors)),
    }, indent=2), encoding="utf-8")
    return path


def load_all(home: Path) -> list[dict]:
    d = _dir(home)
    if not d.is_dir():
        return []
    snaps = [json.loads(p.read_text(encoding="utf-8")) for p in d.glob("*.json")]
    return sorted(snaps, key=lambda s: s["taken_at"])


def missing_sources(snap: dict, expected) -> list:
    """Sources this snapshot can't vouch for: failed or partial (errors), or
    expected now but not part of that pull (enabled later). Old snapshots
    without "sources" fall back to the sources seen in lines and errors."""
    errors = snap.get("errors") or {}
    covered = snap.get("sources")
    if covered is None:
        covered = {d["source"] for d in snap.get("lines", [])} | set(errors)
    return sorted(set(errors) | (set(expected) - set(covered)))


def latest_per_month(snaps: list[dict]) -> dict:
    out: dict = {}
    for s in snaps:  # sorted ascending, later wins
        out[s["month"]] = s
    return dict(sorted(out.items()))
