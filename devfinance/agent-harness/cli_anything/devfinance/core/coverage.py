"""What a snapshot covers, and the one rule for "complete".

A pull records one status per source:

    ok          fetched in full
    partial     fetched, but the source said it left items out (lines kept)
    failed      not fetched: not installed, crashed, timed out, bad output
    not_pulled  enabled, but left out by --source

gaps(snapshot, expected) is the only judge of completeness. Every report
(month, burn, runway) and ledger sync calls it, so a new way of missing
data is handled in one place. A source with no record, e.g. enabled after
the snapshot was taken, is a gap too. Missing data is never read as $0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from cli_anything.devfinance.core.runner import PartialSource, SourceError

STATUSES = ("ok", "partial", "failed", "not_pulled")

# Errors raised while parsing a sibling's JSON. They mean its output didn't
# match the contract: the source failed, and the snapshot says so. Anything
# else is a bug in devfinance and is not caught.
CONTRACT_ERRORS = (KeyError, TypeError, ValueError, ArithmeticError, AttributeError)


def need(out, key: str, kind: type | tuple):
    """out[key], checked. A sibling reply missing a field it always sends, or
    with the wrong type, is a broken contract: raise (→ failed source), never
    read it as empty or zero."""
    if not isinstance(out, dict):
        raise TypeError(f"reply is {type(out).__name__}, not a JSON object")
    if key not in out:
        raise KeyError(f"reply has no {key!r} field (sibling CLI too old or broken?)")
    v = out[key]
    if not isinstance(v, kind) or (kind is str and not v):
        raise TypeError(f"reply field {key!r} is {v!r}, not {getattr(kind, '__name__', kind)}")
    return v


@dataclass
class SourceResult:
    name: str
    status: str
    lines: list = field(default_factory=list)
    error: str | None = None

    def record(self) -> dict:
        return {"status": self.status, "error": self.error, "lines": len(self.lines)}


def collect(name: str, thunk) -> SourceResult:
    """The error boundary for one source call. Always returns a result.
    thunk() returns the source's items (Lines for pull, dicts for find)."""
    try:
        return SourceResult(name, "ok", list(thunk()))
    except PartialSource as e:
        return SourceResult(name, "partial", list(e.lines), str(e))
    except SourceError as e:
        return SourceResult(name, "failed", [], str(e))
    except CONTRACT_ERRORS as e:
        return SourceResult(name, "failed", [], f"unexpected output from {name}: "
                                                f"{type(e).__name__}: {e}")


def records(snap: dict) -> dict:
    """name -> {"status", "error"} for any snapshot version.

    v3: "sources" is a dict of records.
    v2: "sources" is a list of names, "errors" holds the failed ones.
    v1: no "sources": names seen in lines are ok, "errors" are failed.
    """
    src = snap.get("sources")
    if isinstance(src, dict):
        return {k: {"status": v.get("status"), "error": v.get("error")} for k, v in src.items()}
    errors = snap.get("errors") or {}
    names = set(src) if isinstance(src, list) else {d["source"] for d in snap.get("lines", [])}
    out = {n: {"status": "ok", "error": None} for n in names}
    for n, msg in errors.items():
        out[n] = {"status": "failed", "error": msg}
    return out


def gaps(snap: dict, expected) -> dict:
    """name -> reason, for every source this snapshot can't vouch for."""
    recs = records(snap)
    out = {n: f"{r['status']}: {r['error']}" if r.get("error") else str(r["status"])
           for n, r in recs.items() if r.get("status") != "ok"}
    for n in expected:
        if n not in recs:
            out[n] = "not in this snapshot (enabled after it was taken)"
    return dict(sorted(out.items()))
